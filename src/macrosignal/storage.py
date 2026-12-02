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
import math
from pathlib import Path
from typing import Any

import duckdb
import numpy as np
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
    from macrosignal.ingestion.providers import redact_obj

    payload = json.loads(json.dumps(payload, default=str))  # plain JSON types, then redact string values
    _atomic_write(layer("meta") / f"{name}.json", json.dumps(redact_obj(payload), indent=2))


def read_meta(name: str) -> Any | None:
    """Read stored metadata with API keys redacted. Never writes (healing on disk is `scrub_meta`'s job)."""
    from macrosignal.ingestion.providers import redact_obj

    p = layer("meta") / f"{name}.json"
    if not p.exists():
        return None
    try:
        return redact_obj(json.loads(p.read_text(encoding="utf-8")))
    except ValueError:  # corrupt file: treat as missing
        return None


def scrub_meta() -> int:
    """Redact API keys in stored metadata and model metrics (the CLI runs it before every command).

    Returns the number of files rewritten.
    """
    from macrosignal.ingestion.providers import redact, redact_obj

    fixed = 0
    for p in [*layer("meta").glob("*.json"), *layer("models").glob("*/metrics.json")]:
        try:
            raw = p.read_text(encoding="utf-8")
        except OSError:
            continue
        try:
            data = json.loads(raw)
            text = json.dumps(redact_obj(data), indent=2) if redact_obj(data) != data else raw
        except ValueError:  # not valid JSON: fall back to redacting the text
            text = redact(raw)
        if text != raw:
            _atomic_write(p, text)  # let failures propagate: the CLI warns when unredacted files remain
            fixed += 1
    return fixed


def _redact_obj(x: Any) -> Any:
    from macrosignal.ingestion.providers import redact_obj

    return redact_obj(x)


def _json_safe(x: Any) -> Any:
    """Replace NaN/inf with None so metrics.json is valid JSON for non-Python readers."""
    if isinstance(x, dict):
        return {k: _json_safe(v) for k, v in x.items()}
    if isinstance(x, list | tuple):
        return [_json_safe(v) for v in x]
    if isinstance(x, float | np.floating):
        return float(x) if math.isfinite(x) else None
    if x is pd.NaT:
        return None
    return x


def save_model_artifacts(result) -> Path:
    """Write a versioned model run to models/<version>/ and point models/latest.json at it."""
    d = layer("models") / result.version
    d.mkdir(parents=True, exist_ok=True)
    for name, frame in (("predictions", result.predictions), ("explanations", result.explanations)):
        tmp = d / f"{name}.parquet.tmp"
        frame.to_parquet(tmp, index=False)
        tmp.replace(d / f"{name}.parquet")
    _atomic_write(
        d / "metrics.json",
        json.dumps(
            _redact_obj(json.loads(json.dumps(_json_safe(result.metrics), default=str))), indent=2, allow_nan=False
        ),
    )
    _atomic_write(layer("models") / "latest.json", json.dumps({"version": result.version}))
    _prune_model_versions(keep=KEEP_MODEL_VERSIONS, current=result.version)
    return d


KEEP_MODEL_VERSIONS = 12


def _atomic_write(path: Path, text: str) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def _prune_model_versions(keep: int, current: str) -> None:
    """Keep the current run plus the newest `keep - 1` others (version ids start with YYYYMMDD)."""
    import shutil

    others = sorted((p for p in layer("models").iterdir() if p.is_dir() and p.name != current), key=lambda p: p.name)
    for p in others[: max(0, len(others) - (keep - 1))]:
        shutil.rmtree(p, ignore_errors=True)


def load_model_artifacts() -> tuple[dict, pd.DataFrame, pd.DataFrame] | None:
    p = layer("models") / "latest.json"
    if not p.exists():
        return None
    d = layer("models") / json.loads(p.read_text(encoding="utf-8"))["version"]
    if not (d / "metrics.json").exists():
        return None
    return (
        json.loads((d / "metrics.json").read_text(encoding="utf-8")),
        pd.read_parquet(d / "predictions.parquet"),
        pd.read_parquet(d / "explanations.parquet"),
    )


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


def frame_mode(df) -> str | None:
    """Data mode (open | restricted | mixed) a stored frame was built in; None if there is no frame or no rows.

    Frames from before the open-data change (PLAN.md Phase 5) have no data_mode column and used restricted sources.
    """
    if df is None or df.empty:
        return None
    if "data_mode" not in df.columns:
        return "restricted"
    modes = set(df["data_mode"].dropna().unique())
    return modes.pop() if len(modes) == 1 else "mixed"


def log_mode(log: dict | None) -> str | None:
    """Data mode of a stored refresh log; None if there is none. Logs from before Phase 5 were restricted."""
    return None if not log else log.get("data_mode", "restricted")


def stored_modes(log: dict | None, features, scores) -> dict[str, str]:
    """Modes of the stored refresh, features and scores that are known (missing ones are left out)."""
    found = {"refresh": log_mode(log), "features": frame_mode(features), "scores": frame_mode(scores)}
    return {k: v for k, v in found.items() if v is not None}
