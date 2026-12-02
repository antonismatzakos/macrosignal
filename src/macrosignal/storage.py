"""Parquet storage layers and DuckDB access.

Layers (under data/, git-ignored):
  raw/<SERIES>.parquet          provider output, one file per series, full metadata
  processed/observations.parquet validated union of all raw series
  features/features.parquet      point-in-time features per (asof, indicator)
  scores/scores.parquet          composite/category scores per asof
  scores/contributions.parquet   indicator-level risk and contributions per asof
  meta/*.json                    refresh log, validation report, data mode
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import duckdb
import pandas as pd

from macrosignal.paths import layer
from macrosignal.validation.schema import coerce, empty_observations


def raw_path(series_id: str) -> Path:
    return layer("raw") / f"{series_id}.parquet"


def read_raw(series_id: str) -> pd.DataFrame:
    p = raw_path(series_id)
    return coerce(pd.read_parquet(p)) if p.exists() else empty_observations()


def write_raw(series_id: str, df: pd.DataFrame) -> None:
    coerce(df).to_parquet(raw_path(series_id), index=False)


def observations_path() -> Path:
    return layer("processed") / "observations.parquet"


def read_observations() -> pd.DataFrame:
    p = observations_path()
    return coerce(pd.read_parquet(p)) if p.exists() else empty_observations()


def write_frame(df: pd.DataFrame, layer_name: str, name: str) -> Path:
    p = layer(layer_name) / f"{name}.parquet"
    df.to_parquet(p, index=False)
    return p


def read_frame(layer_name: str, name: str) -> pd.DataFrame | None:
    p = layer(layer_name) / f"{name}.parquet"
    return pd.read_parquet(p) if p.exists() else None


def write_meta(name: str, payload: Any) -> None:
    (layer("meta") / f"{name}.json").write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")


def read_meta(name: str) -> Any | None:
    p = layer("meta") / f"{name}.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def connect() -> duckdb.DuckDBPyConnection:
    """In-memory DuckDB connection with views over every existing Parquet layer."""
    con = duckdb.connect()
    views = {
        "observations": layer("processed") / "observations.parquet",
        "features": layer("features") / "features.parquet",
        "scores": layer("scores") / "scores.parquet",
        "contributions": layer("scores") / "contributions.parquet",
    }
    for name, path in views.items():
        if path.exists():
            con.execute(f"CREATE VIEW {name} AS SELECT * FROM read_parquet('{path.as_posix()}')")
    return con
