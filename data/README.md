# data/

Runtime storage, created by `python -m macrosignal all`. It is git-ignored because several sources are
copyrighted by third parties (see `docs/research.md` §3), so their data must not be redistributed.

- `raw/`: one Parquet file per source series, with full provenance metadata
- `processed/observations.parquet`: the validated union of all raw series
- `features/features.parquet`: point-in-time features for each (as-of date, indicator)
- `scores/`: composite scores and indicator contributions
- `meta/`: the refresh log and the validation report
