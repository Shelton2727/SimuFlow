# End-to-end local workflow

These commands are run from a fresh checkout in order. Use Python 3.10 or later. Output files and batch folders must not already exist; pick new output names on repeat. The 24-design example is entirely synthetic (exponential cooling), not COMSOL, ANSYS or OpenFOAM output.

```sh
python -m simuflow.workflow plan examples/sweep_grid.json sweep.json
python -m simuflow.workflow run sweep.json demo-batch --step 1 --count 21
python -m simuflow validate demo-batch/manifest.json
python -m simuflow ingest demo-batch/manifest.json --db demo.sqlite
python -m simuflow.workflow export demo.sqlite features.csv
python -m simuflow.workflow report demo.sqlite report.html
python -m pip install ".[ml]"
python -m simuflow.surrogate features.csv examples/candidates.csv ranking.json --features param:amplitude param:offset param:tau --target signal:response:final --model extra-trees --objective min
```

Open report.html locally. ranking.json contains holdout error, mean baseline, fit bounds, excluded rows and ranked predictions. Use the original solver to verify candidate designs. The holdout groups exact selected feature vectors; correlated designs, weather, time or other grouping factors may need separate evaluation. Model selection based on the same holdout would be optimistic. The ranking is a finite candidate comparison, not a global optimizer. Marginal bounds are not a joint domain guarantee.

## Real simulation data

Export a solver's time-series results to comma-separated CSV. The adapt command explicitly maps existing column names to canonical time and signal columns:

```sh
python -m simuflow.workflow adapt solver-export.csv canonical.csv examples/column_mapping.json
```

Edit the mapping for your actual columns. No interpolation, unit conversion, or proprietary native format parser is provided. Create a manifest like examples/manifest.json, with relative paths to the canonical CSVs; validate and ingest as above. Record physical units and solver provenance separately.

## Custom driver contract

The runner can invoke a trusted local Python script via --driver PATH. It receives two positional arguments: absolute input JSON and absolute output CSV paths. The input includes parameters, time grid and signals. The script must produce the exact requested columns and return exit code zero. examples/driver.py demonstrates the contract using synthetic data. For actual solvers write your own integration using your licensed solver API or executable, and supply appropriate --signals. SimuFlow does not install, license or directly support proprietary solvers. Do not execute unknown driver scripts.

Each run has its own folder and input file. External stdout/stderr are captured there. On timeout, nonzero exit, or validation failure a receipt is recorded. A complete batch manifest is only published after all runs pass. Existing batch directories are not overwritten. The runner is local and supports --workers 1 through 8 (default 1). Respect solver license and memory limits. Batch identities include ordered parameter combinations, grid, signals and driver identity. Exact repeats share run IDs; different batches do not. External dependencies, solver versions and hardware are not fingerprinted. Nondeterministic output under the same identity is deliberately rejected. No remote execution, process-tree kill guarantee, resume or distributed scheduler is claimed.

## Desktop launcher

Run `python -m simuflow.desktop` on a system with Tk and a graphical session. Edit the parameter grid, choose a fresh workspace, optionally select your own trusted Python driver or a candidate CSV, and run the pipeline. Leave candidates blank if ML is not installed. A headless orchestration test exercises this path; graphical widget interactions are not covered by CI. Use the CLI on headless servers.

## Limits

Up to 1000 grid combinations and 10000 time points per sweep; the core validator reads batches into memory. HTML reports show up to 100 runs with downsampled first-signal plots; CSV export contains all run summaries. Models require scikit-learn and NumPy; they are fitted in memory, no persistent model format or online API. Tests use synthetic data, not physical validation.
