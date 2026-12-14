"""Local, solver-agnostic parameter sweeps and analysis (trusted inputs only)."""
import argparse
import csv
import html
import hashlib
import itertools
import json
import math
import sqlite3
import subprocess
import sys
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from .core import load_batch, summarize, ValidationError
from . import __version__


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write_json(path, value):
    with Path(path).open("x", encoding="utf-8") as out:
        json.dump(value, out, indent=2, allow_nan=False)
        out.write("\n")


def numeric(value):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValidationError("Expected a finite numeric parameter")
    return value


def grid(spec):
    """Create a deterministic, bounded Cartesian grid from numeric axes."""
    if not isinstance(spec, dict) or not spec:
        raise ValidationError("Grid must be a nonempty JSON object")
    names = sorted(spec)
    axes = []
    size = 1
    for name in names:
        values = spec[name]
        if not name.strip() or not isinstance(values, list) or not values:
            raise ValidationError("Each named axis must have at least one value")
        values = [numeric(v) for v in values]
        if len(set(values)) != len(values):
            raise ValidationError("Duplicate axis value")
        size *= len(values)
        if size > 1000:
            raise ValidationError("Maximum 1000 combinations per sweep")
        axes.append(values)
    return [dict(zip(names, values)) for values in itertools.product(*axes)]


def create_plan(spec_path, destination):
    spec = read_json(spec_path)
    plan = {"schema_version": 1, "runs": grid(spec)}
    write_json(destination, plan)
    return plan


def synthetic(params, destination, time):
    """Demonstration only: exponential cooling, not a solver simulation."""
    if set(params) != {"amplitude", "tau", "offset"}:
        raise ValidationError("Synthetic driver requires amplitude, tau, offset")
    a, tau, offset = (numeric(params[k]) for k in ("amplitude", "tau", "offset"))
    if tau <= 0:
        raise ValidationError("tau must be positive")
    with destination.open("x", encoding="utf-8", newline="") as out:
        writer = csv.writer(out)
        writer.writerow(["time", "response"])
        for i in range(time["count"]):
            t = i * time["step"]
            writer.writerow([t, offset + a * math.exp(-t / tau)])


def execute_plan(plan_path, directory, step=1.0, count=21, driver=None,
                 signals=None, timeout=60, workers=1):
    """Bounded local execution in a fresh folder; publish manifest only if all pass.

    A custom Python driver is explicitly trusted code; no shell is used. Driver
    arguments are INPUT_JSON OUTPUT_CSV, both absolute paths. Driver input
    contains parameters, time grid and signals. A driver writes the exact CSV
    defined by the manifest and exits zero. Logs remain per-run.
    """
    if not math.isfinite(step) or step <= 0 or not 1 <= count <= 10000:
        raise ValidationError("Positive finite step and 1..10000 points required")
    if not math.isfinite(step * (count - 1)) or not math.isfinite(timeout) or timeout <= 0:
        raise ValidationError("Invalid time grid or timeout")
    if type(workers) is not int or not 1 <= workers <= 8:
        raise ValidationError('workers must be an integer in 1..8')
    plan = read_json(plan_path)
    if not isinstance(plan, dict) or plan.get("schema_version") != 1:
        raise ValidationError("Expected plan schema_version 1")
    runs = plan.get("runs")
    if not isinstance(runs, list) or not 1 <= len(runs) <= 1000:
        raise ValidationError("Expected 1..1000 runs")
    identities = set()
    for p in runs:
        if not isinstance(p, dict) or not p:
            raise ValidationError("Parameters must be nonempty objects")
        for name, value in p.items():
            if not name.strip():
                raise ValidationError("Empty parameter name")
            numeric(value)
        identity = tuple(sorted(p.items()))
        if identity in identities:
            raise ValidationError("Duplicate parameter combination")
        identities.add(identity)
    time = {"start": 0, "step": step, "count": count}
    signals = ["response"] if signals is None else signals
    if (not isinstance(signals, list) or not signals or
        any(not isinstance(s, str) or not s.strip() or s in ("time", "run_id") for s in signals) or
        len(set(signals)) != len(signals)):
        raise ValidationError("Invalid signal names")
    if driver is None and signals != ["response"]:
        raise ValidationError("Synthetic driver only produces response")
    if driver is not None:
        driver = Path(driver).resolve(strict=True)
        if not driver.is_file():
            raise ValidationError("Driver must be a Python file")
    root = Path(directory).resolve()
    root.mkdir(parents=False, exist_ok=False)
    provenance = {"kind": "synthetic", "version": __version__} if driver is None else {
        "kind": "external-python", "script_sha256": hashlib.sha256(driver.read_bytes()).hexdigest(),
        "version": __version__}
    spec = {"schema_version": 1, "runs": runs, "time": time, "signals": signals, "driver": provenance}
    batch_sha = hashlib.sha256(json.dumps(spec, sort_keys=True, allow_nan=False,
                                         separators=(",", ":")).encode("utf-8")).hexdigest()
    write_json(root / "batch.json", dict(spec, batch_sha256=batch_sha))
    template = {"schema_version": 1, "time": time, "signals": signals}

    def execute_one(item):
        i, params = item
        name = f"run-{i:04d}"
        rid = f"B-{batch_sha}-{i:04d}"
        folder = root / name
        folder.mkdir()
        destination = folder / "result.csv"
        input_file = folder / "input.json"
        write_json(input_file, {"parameters": params, "time": time, "signals": signals})
        entry = {"id": rid, "file": f"{name}/result.csv", "parameters": params}
        receipt = {"id": rid, "folder": name, "status": "failed"}
        try:
            if driver is None:
                synthetic(params, destination, time)
            else:
                if hashlib.sha256(driver.read_bytes()).hexdigest() != provenance["script_sha256"]:
                    raise ValidationError("Driver content changed")
                with (folder / "stdout.log").open("wb") as stdout, (folder / "stderr.log").open("wb") as stderr:
                    proc = subprocess.run([sys.executable, str(driver), str(input_file), str(destination)],
                                          cwd=folder, stdout=stdout, stderr=stderr, timeout=timeout, check=False)
                if proc.returncode != 0:
                    raise ValidationError(f"Driver returned {proc.returncode}")
            check = root / f"checking-{i:04d}.json"
            write_json(check, dict(template, runs=[entry]))
            try:
                entry["sha256"] = load_batch(check)[0]["sha256"]
            finally:
                check.unlink()
            receipt["status"] = "passed"
        except (OSError, ValueError, OverflowError, subprocess.SubprocessError, csv.Error) as exc:
            receipt["error"] = str(exc)
            entry = None
        return entry, receipt

    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(execute_one, enumerate(runs, 1)))
    entries = [entry for entry, _ in results if entry is not None]
    write_json(root / "receipts.json", [receipt for _, receipt in results])
    if len(entries) != len(runs):
        raise ValidationError(f"Batch incomplete; see {root / 'receipts.json'}")
    draft = root / "manifest.pending.json"
    write_json(draft, dict(template, runs=entries))
    draft.rename(root / "manifest.json")
    return {"runs": len(runs), "batch_sha256": batch_sha, "manifest": str(root / "manifest.json")}


def export_features(database, destination):
    """One row per run; parameters and each signal statistic are separate columns."""
    runs = summarize(database)
    if not runs:
        raise ValidationError("No runs to export")
    rows = []
    for run in runs:
        row = {"run_id": run["id"]}
        for key, value in run["parameters"].items():
            if not isinstance(value, (dict, list)):
                row["param:" + key] = value
        for signal, stats in run["signals"].items():
            for key, value in stats.items():
                row[f"signal:{signal}:{key}"] = value
        rows.append(row)
    fields = ["run_id"] + sorted(set().union(*(row.keys() for row in rows)) - {"run_id"})
    with Path(destination).open("x", encoding="utf-8", newline="") as out:
        writer = csv.DictWriter(out, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    return {"rows": len(rows), "columns": fields}


def adapt_csv(source, destination, mapping_path):
    """Map named CSV columns to canonical output; no unit conversion or interpolation."""
    mapping = read_json(mapping_path)
    if (not isinstance(mapping, dict) or "time" not in mapping or len(mapping) < 2 or
        any(not isinstance(k, str) or not k.strip() or not isinstance(v, str) or not v.strip()
            for k, v in mapping.items()) or len(set(mapping.values())) != len(mapping)):
        raise ValidationError("Mapping must map time and signal names to distinct source columns")
    fields = ["time"] + [k for k in mapping if k != "time"]
    rows = []
    with Path(source).open(encoding="utf-8-sig", newline="") as src:
        reader = csv.DictReader(src)
        if reader.fieldnames is None or len(set(reader.fieldnames)) != len(reader.fieldnames) or not set(mapping.values()).issubset(reader.fieldnames):
            raise ValidationError("Missing or ambiguous source columns")
        for row in reader:
            if None in row or any(v is None for v in row.values()):
                raise ValidationError("Malformed CSV row")
            rows.append([numeric(float(row[mapping[k]])) for k in fields])
    if not rows:
        raise ValidationError("No source rows")
    with Path(destination).open("x", encoding="utf-8", newline="") as out:
        writer = csv.writer(out)
        writer.writerow(fields)
        writer.writerows(rows)
    return {"rows": len(rows), "columns": fields}


def report(database, destination):
    """Standalone HTML summary with downsampled per-run sparklines (first signal)."""
    runs = summarize(database)
    escape = html.escape
    blocks = []
    uri = Path(database).resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as conn:
        for run in runs[:100]:
            signal = next(iter(run["signals"]))
            values = [json.loads(v)[signal] for (v,) in conn.execute(
                "SELECT signals FROM points WHERE run_id=? ORDER BY time", (run["id"],))]
            stride = max(1, math.ceil(len(values) / 499))
            sample = values[::stride]
            if (len(values) - 1) % stride:
                sample.append(values[-1])
            indices = list(range(0, len(values), stride))
            if indices[-1] != len(values) - 1:
                indices.append(len(values) - 1)
            scale = max(1, max(abs(v) for v in sample))
            normalized = [v / scale for v in sample]
            low, high = min(normalized), max(normalized)
            coords = " ".join(
                f"{10+280*i/max(1,len(values)-1):.2f},{80-70*(v-low)/(high-low or 1):.2f}"
                for i,v in zip(indices, normalized))
            rows = "".join(
                "<tr><th>" + escape(name) + "</th>" +
                "".join(f"<td>{value:.6g}</td>" for value in (s["min"],s["max"],s["mean"],s["final"])) + "</tr>"
                for name,s in run["signals"].items())
            blocks.append(f'<section><h2>{escape(run["id"])}</h2><p>{run["count"]} points; '
                          f'{run["start"]:.6g} to {run["end"]:.6g}</p>'
                          f'<p>Parameters: {escape(json.dumps(run["parameters"], ensure_ascii=False))}</p>'
                          f'<svg viewBox="0 0 300 90" role="img" aria-label="{escape(signal, quote=True)} time series">'
                          f'<polyline points="{coords}" fill="none" stroke="#156780" stroke-width="2"/></svg>'
                          f'<p>{escape(signal)} (scaled per run, display only)</p>'
                          '<table><thead><tr><th>Signal</th><th>Min</th><th>Max</th><th>Mean</th><th>Final</th></tr></thead>'
                          f'<tbody>{rows}</tbody></table></section>')
    document = ('<!doctype html><html lang="en"><meta charset="utf-8"><title>SimuFlow report</title>'
                '<style>body{font:16px system-ui;max-width:900px;margin:2rem auto;padding:1rem;color:#223}'
                'section{border-top:1px solid #ccc;padding:1rem 0}svg{width:100%;max-width:450px}'
                'td,th{padding:.4rem .8rem;text-align:left}table{border-collapse:collapse}</style>'
                f'<h1>SimuFlow data report</h1><p>{len(runs)} runs; showing up to 100. '
                'Descriptive statistics only, not physical validation.</p>' + "".join(blocks) + '</html>')
    with Path(destination).open("x", encoding="utf-8") as out:
        out.write(document)
    return {"runs": len(runs), "shown": min(len(runs), 100)}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("plan"); p.add_argument("grid"); p.add_argument("output")
    r = sub.add_parser("run"); r.add_argument("plan"); r.add_argument("directory")
    r.add_argument("--step", type=float, default=1.0); r.add_argument("--count", type=int, default=21)
    r.add_argument("--driver"); r.add_argument("--signals", nargs="+")
    r.add_argument("--timeout", type=float, default=60); r.add_argument("--workers", type=int, default=1)
    e = sub.add_parser("export"); e.add_argument("db"); e.add_argument("output")
    a = sub.add_parser("adapt"); a.add_argument("source"); a.add_argument("output"); a.add_argument("mapping")
    h = sub.add_parser("report"); h.add_argument("db"); h.add_argument("output")
    args = parser.parse_args(argv)
    try:
        if args.command == "plan":
            result = create_plan(args.grid, args.output)
        elif args.command == "run":
            result = execute_plan(args.plan, args.directory, args.step, args.count, args.driver, args.signals, args.timeout, args.workers)
        elif args.command == "export":
            result = export_features(args.db, args.output)
        elif args.command == "adapt":
            result = adapt_csv(args.source, args.output, args.mapping)
        else:
            result = report(args.db, args.output)
        print(json.dumps(result, allow_nan=False))
        return 0
    except (OSError, ValueError, OverflowError, sqlite3.Error, csv.Error) as exc:
        print(f"simuflow-workflow: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
