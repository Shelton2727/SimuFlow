# SimuFlow

A small, solver-agnostic toolkit for reproducible simulation time-series batches. Validate exported CSV files, index runs in SQLite, detect identity conflicts and summarize results before downstream analysis or machine learning.

[中文说明](README.zh-CN.md) · [Contributing](CONTRIBUTING.md)

**Status:** early prototype (v0.1.0). The example data are synthetic; no solver or private research data is included. No user base or external adoption is claimed.

## Quick start

Python 3.10+; runtime uses only the standard library. From the repository root:

```sh
python -m simuflow validate examples/manifest.json
python -m simuflow ingest examples/manifest.json --db demo.sqlite
python -m simuflow ingest examples/manifest.json --db demo.sqlite
python -m simuflow summary --db demo.sqlite --output summary.json
python -m unittest discover -s tests -v
```

The first ingest inserts two runs; repeating it skips both. The summary reports per-run minimum, maximum, arithmetic mean and final value. Optional installation: `python -m pip install .` (then use `simuflow` instead of `python -m simuflow`).

## Manifest format

See `examples/manifest.json`. Schema version 1 requires a time grid (`start`, `step`, `count`), ordered signal names and runs with unique IDs, relative CSV paths, optional `parameters` objects and optional lowercase SHA-256 hashes. All runs in a batch share the same grid and columns. CSV headers must be exactly `time` followed by the declared signals; values must be finite. Units are chosen by the dataset author and should be documented separately.

## Guarantees and limits

- Full-batch validation before opening the database for writes; transactional inserts with rollback on conflicting run identity.
- Idempotence is based on the run ID, original file SHA-256 and canonicalized metadata. Different run IDs are not deduplicated.
- Files cannot resolve outside the manifest directory. The toolkit is intended for trusted local data, not an internet-facing upload service.
- Validation checks structure and consistency, not physical correctness. Summaries are descriptive, not predictions. All rows are held in memory; use modest batches.
- No solver launching, distributed scheduling, model fitting or GUI in v0.1.0. These are potential extensions, not implemented features.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Licensed under [MIT](LICENSE).
