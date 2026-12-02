"""Recession-onset targets and label availability.

onset_h(t) = 1 if an NBER recession starts in months t+1 ... t+h (month of t excluded).
Rows whose own month is in recession are not eligible for the onset task.
"""

from __future__ import annotations

import pandas as pd

from macrosignal.config import Settings


def month(ts: pd.Timestamp) -> pd.Period:
    return pd.Timestamp(ts).to_period("M")


def recession_months(observations: pd.DataFrame) -> pd.Series:
    """Final NBER chronology (latest vintage of USREC), indexed by month period, values 0/1."""
    r = observations[observations["series_id"] == "USREC"]
    r = r.sort_values(["observation_date", "realtime_start"]).drop_duplicates("observation_date", keep="last")
    s = pd.Series(r["value"].to_numpy(), index=pd.PeriodIndex(r["observation_date"], freq="M"))
    return s.dropna().astype(int)


def onset_months(rec: pd.Series) -> list[pd.Period]:
    """First month of each recession (USREC switches 0 -> 1)."""
    prev = rec.shift(1)
    return [m for m in rec.index[(rec == 1) & (prev == 0)]]


def announcement_dates(
    onsets: list[pd.Period], settings: Settings, assumed_lag_months: int
) -> dict[pd.Period, pd.Timestamp]:
    """Date each onset became known: NBER peak announcement, or an assumed lag when none is dated.

    The NBER peak month is the month before the first recession month.
    """
    peaks = {
        pd.Period(a.turning_point, "M"): pd.Timestamp(a.announced)
        for a in settings.nber_announcements
        if a.type == "peak"
    }
    out = {}
    for o in onsets:
        peak = o - 1
        out[o] = peaks.get(peak, (peak + assumed_lag_months).to_timestamp(how="end").normalize())
    return out


def build_targets(asof_dates: pd.DatetimeIndex, rec: pd.Series, horizons: list[int]) -> pd.DataFrame:
    """One row per forecast date: in_recession flag, onset_{h} targets, and the onset month hit (if any)."""
    onsets = onset_months(rec)
    last_known = rec.index.max()
    rows = []
    for t in asof_dates:
        m = month(t)
        row = {"asof": t, "in_recession": int(rec.get(m, 0)) == 1 if m in rec.index else None}
        for h in horizons:
            if m + h > last_known:
                row[f"onset_{h}"] = None  # outcome not yet observable
                row[f"onset_month_{h}"] = None
                continue
            hit = [o for o in onsets if m < o <= m + h]
            row[f"onset_{h}"] = int(bool(hit))
            row[f"onset_month_{h}"] = hit[0] if hit else None
        rows.append(row)
    return pd.DataFrame(rows)


def label_usable(
    t: pd.Timestamp,
    h: int,
    y: int,
    onset: pd.Period | None,
    refit_date: pd.Timestamp,
    announced: dict[pd.Period, pd.Timestamp],
    confirmation_months: int,
) -> bool:
    """Could the label of row t have been known at `refit_date`?"""
    m, T = month(t), month(refit_date)
    if m + h + confirmation_months <= T:
        return True
    if y == 1 and onset is not None:
        return announced[onset] <= refit_date
    return False
