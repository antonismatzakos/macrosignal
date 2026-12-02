# Architecture

```
          config/indicators.yaml  config/settings.yaml   (Pydantic-validated)
                         │
 FRED API / ALFRED ──► ingestion.providers ──► validation.schema ──► data/raw/<SERIES>.parquet
 (CSV dev fallback)      retries, backoff         schema, temporal          │
 (synthetic demo)        lag rules / vintages     integrity checks          ▼
                                                              data/processed/observations.parquet
                                                                            │
                                                     features.pit.PointInTimeStore.snapshot(asof)
                                                                            │  only rows with available_date <= asof
                                                                            ▼
                                       features.builder (monthly grid, trailing transforms, expanding stats)
                                                                            │
                                                                data/features/features.parquet
                                                                            ▼
                                       scoring.composite (indicator → category → composite, reliability)
                                                                            │
                                         data/scores/{scores,contributions}.parquet ──► app/ (Streamlit)
                                                                            │
                                                        reporting.health ──► Data health page
```

## Observation schema

| Column | Meaning |
|---|---|
| `series_id` | FRED series id |
| `observation_date` | Period the value refers to (FRED convention) |
| `value` | Float. Missing stays NaN and is never filled |
| `available_date` | First date the value could have been known (ALFRED `realtime_start`, or a lag rule) |
| `realtime_start` / `realtime_end` | Vintage validity window. For non-vintage data, start = retrieval date |
| `retrieved_at` | Retrieval timestamp |
| `source`, `provider`, `unit`, `frequency` | Provenance |
| `availability_method` | `vintage`, `lag_rule`, `lag_rule_previntage` or `synthetic` |
| `is_synthetic` | True only for demo/test data |

## Key design properties

- **No look-ahead by construction.** Each feature row is computed from a snapshot that contains only what had been published by that date, with the latest vintage that existed then. Windows look backwards only, statistics are expanding, and nothing is back-filled. `tests/test_point_in_time.py` corrupts every value published after the as-of date and injects a later revision, then checks that the features at the as-of date do not change.
- **Graceful degradation.** A failed fetch or validation keeps the previous raw file and is logged in `meta/refresh_log.json`. The scheduled workflows keep no data between runs, so there they have no previous file: if any series the pipeline uses (an active indicator input or the recession label) fails, `health --strict` fails the run; a failed series the pipeline does not use is only a warning. Staleness is computed per indicator, and a stale or missing critical input marks the composite *unreliable*.
- **Separation of layers.** Raw, processed, features and scores are written as separate Parquet files. `macrosignal.storage.connect()` exposes them as DuckDB views for ad-hoc SQL.
- **Data refresh is separate from modelling.** `refresh.yml` only refreshes data and recomputes scores; `retrain.yml` runs the monthly walk-forward backtest and refit and reports the acceptance verdict in the job summary. Neither uploads data or model artefacts, because they are built from copyrighted series. Both gate on `health --strict`. Operations: [operations.md](operations.md).
- **Extensibility.** A new country or provider means a new `Provider` subclass plus registry entries. Indicators are defined by configuration (`construction`, `signal`, `direction`, `threshold`) rather than code.

## Performance

A full point-in-time rebuild covers about 800 month-end dates × 12 indicators and takes roughly 50 seconds on one CPU, because every snapshot is recomputed from scratch. That is acceptable for a daily batch job. Incremental snapshotting is a possible later optimisation.
