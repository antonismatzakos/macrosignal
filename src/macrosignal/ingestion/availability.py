"""Publication-lag rules: when would an observation have been publicly available?"""

from __future__ import annotations

import pandas as pd

from macrosignal.config import RawSeriesConfig


def period_end(obs_dates: pd.Series, frequency: str) -> pd.Series:
    """End of the period an observation refers to.

    FRED dates monthly/quarterly observations at the period start; weekly series (ICSA, NFCI,
    STLFSI4) are dated at the end of the week; daily at the day itself.
    """
    d = pd.to_datetime(obs_dates)
    if frequency in ("D", "W"):
        return d
    if frequency == "M":
        return d + pd.offsets.MonthEnd(0)
    if frequency == "Q":
        return d + pd.offsets.QuarterEnd(0)
    raise ValueError(f"unknown frequency {frequency}")


def lag_rule_available_date(obs_dates: pd.Series, cfg: RawSeriesConfig) -> pd.Series:
    """Availability date = reference point (period start or end) + configured lag in days."""
    d = pd.to_datetime(obs_dates)
    ref = d if cfg.lag_reference == "period_start" else period_end(d, cfg.frequency)
    return (ref + pd.to_timedelta(cfg.lag_days, unit="D")).astype("datetime64[ns]")
