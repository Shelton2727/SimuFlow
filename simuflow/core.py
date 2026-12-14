"""Solver-agnostic CSV validation and transactional SQLite indexing."""
import csv
import hashlib
import io
import json
import math
import sqlite3
from pathlib import Path
from contextlib import closing

class ValidationError(ValueError):
    pass


def _number(value, label):
    try:
        if isinstance(value, bool):
            raise ValueError()
        x = float(value)
    except (ValueError, TypeError, OverflowError) as exc:
        raise ValidationError(f'{label}: expected a number') from exc
    if not math.isfinite(x):
        raise ValidationError(f'{label}: non-finite value')
    return x


def load_batch(manifest_path):
    path = Path(manifest_path)
    manifest = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(manifest, dict) or manifest.get('schema_version') != 1:
        raise ValidationError('expected schema_version 1')
    time = manifest.get('time')
    if not isinstance(time, dict):
        raise ValidationError('missing time configuration')
    start = _number(time.get('start'), 'start')
    step = _number(time.get('step'), 'step')
    count = time.get('count')
    if step <= 0 or type(count) is not int or not 1 <= count <= 1_000_000:
        raise ValidationError('positive step and integer count in 1..1000000 required')
    end = start + step * (count - 1)
    if not math.isfinite(end) or (count > 1 and (start + step <= start or end - step >= end)):
        raise ValidationError('time grid not representable')
    signals = manifest.get('signals')
    if (not isinstance(signals, list) or not signals or
        any(not isinstance(s, str) or not s.strip() or s in ('time', 'run_id') for s in signals) or
        len(set(signals)) != len(signals)):
        raise ValidationError('signals must be unique nonempty names excluding time and run_id')
    runs = manifest.get('runs')
    if not isinstance(runs, list) or not runs:
        raise ValidationError('runs must be a nonempty list')
    root = path.resolve().parent
    seen = set()
    results = []
    for run in runs:
        if not isinstance(run, dict):
            raise ValidationError('run must be an object')
        rid = run.get('id')
        filename = run.get('file')
        if not isinstance(rid, str) or not rid.strip() or rid in seen:
            raise ValidationError('run IDs must be nonempty and unique')
        seen.add(rid)
        if not isinstance(filename, str) or not filename or Path(filename).is_absolute():
            raise ValidationError(f'{rid}: expected relative file path')
        source = (root / filename).resolve()
        if not source.is_relative_to(root):
            raise ValidationError(f'{rid}: file escapes manifest directory')
        raw = source.read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        if 'sha256' in run and run['sha256'] != digest:
            raise ValidationError(f'{rid}: SHA-256 mismatch')
        params = run.get('parameters', {})
        if not isinstance(params, dict):
            raise ValidationError(f'{rid}: parameters must be an object')
        metadata = json.dumps({'parameters': params, 'time': {'start': start, 'step': step, 'count': count}, 'signals': signals}, sort_keys=True, allow_nan=False)
        reader = csv.DictReader(io.StringIO(raw.decode('utf-8-sig'), newline=''))
        if reader.fieldnames != ['time', *signals]:
            raise ValidationError(f'{rid}: expected columns time,{",".join(signals)}')
        rows = []
        previous = None
        for i, row in enumerate(reader):
            if i >= count or None in row or any(v is None for v in row.values()):
                raise ValidationError(f'{rid}: invalid row {i+1}')
            t = _number(row['time'], f'{rid} row {i+1} time')
            expected = start + i * step
            if abs(t - expected) > abs(step)*1e-7 or (previous is not None and t <= previous):
                raise ValidationError(f'{rid}: time grid mismatch at row {i+1}')
            previous = t
            rows.append((t, {s: _number(row[s], f'{rid} row {i+1} {s}') for s in signals}))
        if len(rows) != count:
            raise ValidationError(f'{rid}: expected {count} rows, got {len(rows)}')
        results.append({'id': rid, 'sha256': digest, 'metadata': metadata, 'rows': rows})
    return results


def ingest(manifest_path, database):
    """Validate whole batch first. Any conflict rolls back all inserts."""
    batch = load_batch(manifest_path)
    added = skipped = 0
    with closing(sqlite3.connect(database)) as conn, conn:
        conn.execute('PRAGMA foreign_keys = ON')
        conn.execute('BEGIN IMMEDIATE')
        conn.execute('CREATE TABLE IF NOT EXISTS runs (id TEXT PRIMARY KEY, sha256 TEXT NOT NULL, metadata TEXT NOT NULL)')
        conn.execute('CREATE TABLE IF NOT EXISTS points (run_id TEXT NOT NULL REFERENCES runs(id), time REAL NOT NULL, signals TEXT NOT NULL, PRIMARY KEY(run_id,time))')
        for run in batch:
            old = conn.execute('SELECT sha256, metadata FROM runs WHERE id=?', (run['id'],)).fetchone()
            if old is not None:
                if old != (run['sha256'], run['metadata']):
                    raise ValidationError(f"{run['id']}: existing identity has different content or metadata")
                skipped += 1
                continue
            conn.execute('INSERT INTO runs VALUES (?,?,?)', (run['id'], run['sha256'], run['metadata']))
            conn.executemany('INSERT INTO points VALUES (?,?,?)', ((run['id'], t, json.dumps(s, sort_keys=True)) for t,s in run['rows']))
            added += 1
    return {'inserted': added, 'skipped': skipped, 'validated': len(batch)}


def summarize(database):
    """Return deterministic per-run statistics, without modifying the DB."""
    uri = Path(database).resolve().as_uri() + '?mode=ro'
    output = []
    with closing(sqlite3.connect(uri, uri=True)) as conn:
        for rid, digest, metadata in conn.execute('SELECT id,sha256,metadata FROM runs ORDER BY id'):
            meta = json.loads(metadata)
            rows = [(t,json.loads(s)) for t,s in conn.execute('SELECT time,signals FROM points WHERE run_id=? ORDER BY time', (rid,))]
            stats = {}
            for s in meta['signals']:
                values = [v[s] for _,v in rows]
                stats[s] = {'min': min(values), 'max': max(values), 'mean': math.fsum(v/len(values) for v in values), 'final': values[-1]}
            output.append({'id': rid, 'sha256': digest, 'parameters': meta['parameters'], 'count': len(rows), 'start': rows[0][0], 'end': rows[-1][0], 'signals': stats})
    return output
