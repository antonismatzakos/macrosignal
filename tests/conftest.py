"""Shared fixtures. All tests use synthetic data and a temporary data directory; no network."""

from __future__ import annotations

import pandas as pd
import pytest

from macrosignal.config import RawSeriesConfig, load_registry, load_settings
from macrosignal.ingestion.providers import FAR_FUTURE, _frame


@pytest.fixture(autouse=True)
def tmp_data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("MACROSIGNAL_DATA_DIR", str(tmp_path / "data"))
    for k in (
        "FRED_API_KEY",
        "MACROSIGNAL_ALLOW_CSV",
        "MACROSIGNAL_VINTAGES",
        "MACROSIGNAL_RESTRICTED_SOURCES",
        "MACROSIGNAL_PUBLIC",
    ):
        monkeypatch.delenv(k, raising=False)
    return tmp_path / "data"


@pytest.fixture(scope="session")
def registry():
    return load_registry(include_restricted=False)  # session fixture: built before the env var is cleared


@pytest.fixture(scope="session")
def settings():
    return load_settings()


MONTHLY = RawSeriesConfig(frequency="M", unit="x", source="test", licence="test", lag_days=10)


def make_obs(
    series_id: str,
    dates,
    values,
    available=None,
    realtime_start=None,
    cfg: RawSeriesConfig = MONTHLY,
    method: str = "lag_rule",
) -> pd.DataFrame:
    """Build a canonical observation frame by hand."""
    obs = pd.Series(pd.to_datetime(list(dates)))
    from macrosignal.ingestion.availability import lag_rule_available_date

    avail = pd.Series(pd.to_datetime(list(available))) if available is not None else lag_rule_available_date(obs, cfg)
    rts = pd.Series(pd.to_datetime(list(realtime_start))) if realtime_start is not None else avail
    return _frame(
        series_id,
        cfg,
        obs,
        pd.Series(list(values), dtype=float),
        avail,
        rts,
        pd.Series([FAR_FUTURE] * len(obs)),
        "test",
        method,
        pd.Timestamp("2026-01-01"),
    )
