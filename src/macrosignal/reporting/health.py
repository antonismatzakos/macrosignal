"""Data health: freshness, coverage, missing values and validation results per raw series."""

from __future__ import annotations

import pandas as pd

from macrosignal.config import Registry, Settings


def series_health(
    observations: pd.DataFrame, registry: Registry, settings: Settings, asof: pd.Timestamp | None = None
) -> pd.DataFrame:
    asof = asof or pd.Timestamp.now(tz=None).normalize()
    rows = []
    for sid, cfg in registry.raw_series.items():
        g = observations[observations["series_id"] == sid]
        if g.empty:
            rows.append(
                {
                    "series_id": sid,
                    "status": "missing",
                    "frequency": cfg.frequency,
                    "source": cfg.source,
                    "licence": cfg.licence,
                }
            )
            continue
        latest = g.sort_values(["observation_date", "realtime_start"]).drop_duplicates("observation_date", keep="last")
        last = latest.iloc[-1]
        age = (asof - last["available_date"]).days
        stale = age > settings.staleness_days[cfg.frequency]
        rows.append(
            {
                "series_id": sid,
                "status": "stale" if stale else "fresh",
                "frequency": cfg.frequency,
                "first_observation": latest["observation_date"].min().date(),
                "last_observation": last["observation_date"].date(),
                "last_available": last["available_date"].date(),
                "age_days": age,
                "max_age_days": settings.staleness_days[cfg.frequency],
                "observations": len(latest),
                "missing_values": int(latest["value"].isna().sum()),
                "vintage_rows": int((g["availability_method"] == "vintage").sum()),
                "availability_method": ", ".join(sorted(g["availability_method"].unique())),
                "retrieved_at": g["retrieved_at"].max(),
                "provider": ", ".join(sorted(g["provider"].unique())),
                "synthetic": bool(g["is_synthetic"].any()),
                "revised_history": cfg.revised_history,
                "source": cfg.source,
                "licence": cfg.licence,
            }
        )
    return pd.DataFrame(rows)
