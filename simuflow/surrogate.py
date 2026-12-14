"""Optional scikit-learn surrogate evaluation and finite candidate ranking."""
import argparse
import csv
import json
import math
import sys
from pathlib import Path
from .core import ValidationError
from .workflow import write_json


def load_table(path, columns):
    rows = []
    with Path(path).open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames or len(set(reader.fieldnames)) != len(reader.fieldnames) or not set(columns).issubset(reader.fieldnames):
            raise ValidationError("Missing or ambiguous feature/target columns")
        for row in reader:
            if None in row or any(row[c] is None for c in columns):
                raise ValidationError("Malformed CSV row")
            values = [float(row[c]) for c in columns]
            if not all(math.isfinite(v) for v in values):
                raise ValidationError("Non-finite feature or target")
            rows.append(values)
    if not rows:
        raise ValidationError("Empty table")
    return rows


def evaluate_and_rank(dataset, candidates, features, target, model="extra-trees",
                      objective="min", seed=42, top=10):
    """Group holdout by exact design; retrain all rows, rank in marginal bounds.

    This is an exploratory surrogate, not a physical feasibility certificate.
    No untrusted model deserialization is needed.
    """
    if not features or len(set(features)) != len(features) or target in features:
        raise ValidationError("Choose distinct features and a separate target")
    if objective not in ("min", "max") or top <= 0:
        raise ValidationError("Invalid objective or top count")
    try:
        import numpy as np
        from sklearn.ensemble import ExtraTreesRegressor, RandomForestRegressor
        from sklearn.linear_model import Ridge
        from sklearn.pipeline import make_pipeline
        from sklearn.preprocessing import StandardScaler
        from sklearn.model_selection import GroupShuffleSplit
        from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
    except ImportError as exc:
        raise ValidationError("Install optional ML dependencies: python -m pip install '.[ml]'") from exc
    rows = load_table(dataset, [*features, target])
    designs = {tuple(r[:-1]) for r in rows}
    if len(designs) < 8:
        raise ValidationError("At least eight distinct designs are required for grouped holdout")
    x = np.asarray([r[:-1] for r in rows])
    y = np.asarray([r[-1] for r in rows])
    group_ids = {d: i for i, d in enumerate(sorted(designs))}
    groups = [group_ids[tuple(r[:-1])] for r in rows]
    split = GroupShuffleSplit(n_splits=1, test_size=0.25, random_state=seed)
    train, test = next(split.split(x, y, groups))
    def estimator():
        if model == "extra-trees":
            return ExtraTreesRegressor(n_estimators=120, random_state=seed, n_jobs=1)
        if model == "random-forest":
            return RandomForestRegressor(n_estimators=120, random_state=seed, n_jobs=1)
        if model == "ridge":
            return make_pipeline(StandardScaler(), Ridge(alpha=1.0))
        raise ValidationError("Unknown model")
    def metrics(actual, prediction):
        result = {"mae": float(mean_absolute_error(actual, prediction)),
                  "rmse": math.sqrt(float(mean_squared_error(actual, prediction))),
                  "r2": float(r2_score(actual, prediction)) if len(actual) > 1 and np.ptp(actual) > 0 else None}
        if not all(v is None or math.isfinite(v) for v in result.values()):
            raise ValidationError("Non-finite model metric")
        return result
    holdout = estimator().fit(x[train], y[train])
    score = metrics(y[test], holdout.predict(x[test]))
    baseline = metrics(y[test], np.full(len(test), y[train].mean()))
    lower, upper = x.min(axis=0), x.max(axis=0)
    proposed = load_table(candidates, features)
    accepted = [(i, p) for i,p in enumerate(proposed, 1) if all(lo <= v <= hi for lo,v,hi in zip(lower,p,upper))]
    excluded = [i for i,p in enumerate(proposed, 1) if not all(lo <= v <= hi for lo,v,hi in zip(lower,p,upper))]
    ranked = []
    if accepted:
        final = estimator().fit(x, y)
        predictions = final.predict(np.asarray([p for _,p in accepted]))
        if not all(math.isfinite(float(v)) for v in predictions):
            raise ValidationError("Non-finite predictions")
        ranked = [{"candidate_row": i, "features": dict(zip(features,p)), "prediction": float(value)}
                  for (i,p),value in zip(accepted,predictions)]
        ranked.sort(key=lambda row: row["prediction"], reverse=(objective == "max"))
    return {"model": model, "seed": seed, "objective": objective, "target": target,
            "evaluation": {"strategy": "grouped holdout by exact feature vector",
                           "train_rows": len(train), "test_rows": len(test),
                           "train_designs": len(set(groups[i] for i in train)),
                           "test_designs": len(set(groups[i] for i in test)),
                           "metrics": score, "mean_baseline": baseline},
            "training_bounds": {f: [float(lo),float(hi)] for f,lo,hi in zip(features,lower,upper)},
            "excluded_candidate_rows": excluded, "accepted_candidates": len(accepted),
            "ranked": ranked[:top],
            "warning": "Predictions, not simulations. Marginal bounds do not ensure joint-domain coverage or feasibility; confirm with the original solver."}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("dataset"); p.add_argument("candidates"); p.add_argument("output")
    p.add_argument("--features", nargs="+", required=True); p.add_argument("--target", required=True)
    p.add_argument("--model", choices=["extra-trees", "random-forest", "ridge"], default="extra-trees")
    p.add_argument("--objective", choices=["min", "max"], default="min")
    p.add_argument("--seed", type=int, default=42); p.add_argument("--top", type=int, default=10)
    a = p.parse_args(argv)
    try:
        result = evaluate_and_rank(a.dataset,a.candidates,a.features,a.target,a.model,a.objective,a.seed,a.top)
        write_json(a.output,result)
        print(json.dumps({"accepted": result["accepted_candidates"], "excluded": len(result["excluded_candidate_rows"])}))
        return 0
    except (OSError, ValueError, OverflowError, csv.Error) as exc:
        print(f"simuflow-surrogate: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
