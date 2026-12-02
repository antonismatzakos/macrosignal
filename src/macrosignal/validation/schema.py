"""Schema enforcement for the observation table (raw and processed layers).

Every observation carries full provenance metadata. Validation returns a list of human-readable
failures rather than raising, so the pipeline can quarantine a bad series while keeping the rest.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

OBSERVATION_COLUMNS: dict[str, str] = {
    "series_id": "string",
    "observation_date": "datetime64[ns]",
    "value": "float64",
    "available_date": "datetime64[ns]",
    "realtime_start": "datetime64[ns]",
    "realtime_end": "datetime64[ns]",
    "retrieved_at": "datetime64[ns]",
    "source": "string",
    "provider": "string",
    "unit": "string",
    "frequency": "string",
    "availability_method": "string",
    "is_synthetic": "bool",
}

AVAILABILITY_METHODS = {"vintage", "lag_rule", "lag_rule_previntage", "synthetic"}


@dataclass
class ValidationReport:
    series_id: str
    rows: int
    failures: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.failures

    def as_dict(self) -> dict:
        return {
            "series_id": self.series_id,
            "rows": self.rows,
            "ok": self.ok,
            "failures": self.failures,
            "warnings": self.warnings,
        }


def empty_observations() -> pd.DataFrame:
    return coerce(pd.DataFrame({c: [] for c in OBSERVATION_COLUMNS}))


def coerce(df: pd.DataFrame) -> pd.DataFrame:
    """Cast columns to the canonical dtypes. Missing columns raise KeyError."""
    missing = [c for c in OBSERVATION_COLUMNS if c not in df.columns]
    if missing:
        raise KeyError(f"missing columns: {missing}")
    out = df[list(OBSERVATION_COLUMNS)].copy()
    for col, dtype in OBSERVATION_COLUMNS.items():
        if dtype.startswith("datetime"):
            out[col] = pd.to_datetime(out[col]).astype("datetime64[ns]")
        elif dtype == "float64":
            out[col] = pd.to_numeric(out[col], errors="coerce").astype("float64")
        elif dtype == "bool":
            out[col] = out[col].astype(bool)
        else:
            out[col] = out[col].astype("string")
    return out


def validate_observations(df: pd.DataFrame, series_id: str, now: pd.Timestamp | None = None) -> ValidationReport:
    """Check schema and temporal integrity of one series' observations."""
    rep = ValidationReport(series_id=series_id, rows=len(df))
    missing = [c for c in OBSERVATION_COLUMNS if c not in df.columns]
    if missing:
        rep.failures.append(f"missing columns: {missing}")
        return rep
    if df.empty:
        rep.failures.append("no observations")
        return rep
    now = now or pd.Timestamp.now(tz=None)

    if (df["series_id"] != series_id).any():
        rep.failures.append("rows from another series present")
    if df["observation_date"].isna().any():
        rep.failures.append("null observation_date")
    if df["available_date"].isna().any():
        rep.failures.append("null available_date")
    if (df["available_date"] < df["observation_date"]).any():
        rep.failures.append("available_date earlier than observation_date (impossible availability)")
    if (df["realtime_end"] < df["realtime_start"]).any():
        rep.failures.append("realtime_end earlier than realtime_start")
    dup = df.duplicated(["observation_date", "realtime_start"]).sum()
    if dup:
        rep.failures.append(f"{dup} duplicate (observation_date, realtime_start) rows")
    if (df["observation_date"] > now + pd.Timedelta(days=1)).any():
        rep.failures.append("observation_date in the future")
    bad_method = set(df["availability_method"].dropna().unique()) - AVAILABILITY_METHODS
    if bad_method:
        rep.failures.append(f"unknown availability_method {sorted(bad_method)}")
    vals = df["value"].to_numpy(dtype=float)
    if np.isinf(vals).any():
        rep.failures.append("infinite values")
    n_nan = int(np.isnan(vals).sum())
    if n_nan:
        rep.warnings.append(f"{n_nan} missing values (kept as NaN, never filled)")
    return rep
