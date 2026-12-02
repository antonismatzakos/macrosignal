"""Data health: freshness, coverage, missing values and validation results per raw series."""

from __future__ import annotations

import pandas as pd

from macrosignal.config import Registry, Settings
from macrosignal.ingestion.providers import redact


def series_health(
    observations: pd.DataFrame, registry: Registry, settings: Settings, asof: pd.Timestamp | None = None
) -> pd.DataFrame:
    asof = asof or pd.Timestamp.now(tz=None).normalize()
    rows = []
    for sid, cfg in registry.active_raw_series.items():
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


def critical_series(registry: Registry) -> set[str]:
    """Raw series that feed an active indicator marked critical (the score is unreliable without them)."""
    return {s for ind in registry.active_indicators.values() if ind.critical for s in ind.inputs}


def required_series(registry: Registry) -> set[str]:
    """Raw series the pipeline actually uses: inputs of active indicators, plus label series."""
    used = {s for ind in registry.active_indicators.values() for s in ind.inputs}
    return used | {sid for sid, c in registry.raw_series.items() if c.label}


def health_verdict(
    health: pd.DataFrame, registry: Registry, scores: pd.DataFrame | None, refresh_log: dict | None = None
) -> dict:
    """Pass/fail for unattended runs.

    Fails when a series feeding an active critical indicator is stale or missing, a series the pipeline
    uses (active indicator input or label) is missing or failed to download/validate in the last refresh,
    the latest composite is flagged unreliable, or the data is synthetic. Anything else only warns.
    """
    crit, required = critical_series(registry), required_series(registry)
    errors, warnings = [], []
    for s in (refresh_log or {}).get("series", []):
        if s.get("status") != "ok":
            note = redact(s.get("message") or "no message")
            msg = f"{s['series_id']}: last refresh {s.get('status')} ({note})"
            (errors if s["series_id"] in required else warnings).append(msg)
    for r in health.itertuples(index=False):
        if r.status == "missing":
            (errors if r.series_id in required else warnings).append(f"{r.series_id}: no data")
        elif r.status == "stale":
            msg = f"{r.series_id}: stale ({_cell(r.age_days)} days old, limit {_cell(r.max_age_days)})"
            (errors if r.series_id in crit else warnings).append(msg)
    if "synthetic" in health.columns and health["synthetic"].fillna(False).astype(bool).any():
        errors.append("data is synthetic")
    latest = None
    if scores is None or scores.empty:
        errors.append("no scores")
    else:
        latest = scores.sort_values("asof").iloc[-1]
        if not bool(latest["reliable"]):
            errors.append(f"latest composite unreliable: {latest.get('reliability_notes') or 'see reliability rules'}")
    return {"ok": not errors, "errors": errors, "warnings": warnings, "latest": latest}


def _cell(v) -> str:
    """Blank for missing values; whole numbers without a trailing .0."""
    if v is None or (not isinstance(v, str) and pd.isna(v)):
        return ""
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


def summary_markdown(health: pd.DataFrame, verdict: dict) -> str:
    """Markdown for a CI job summary."""
    lines = ["## MacroSignal data health", ""]
    lines.append("**Status: OK**" if verdict["ok"] else "**Status: FAILED**")
    latest = verdict.get("latest")
    if latest is not None:
        lines.append(
            f"\nLatest composite ({pd.Timestamp(latest['asof']).date()}): **{latest['composite']:.1f}** "
            f"({latest['band']}, {'reliable' if latest['reliable'] else 'unreliable'}). Not a probability."
        )
    for title, items in (("Errors", verdict["errors"]), ("Warnings", verdict["warnings"])):
        if items:
            lines += ["", f"### {title}", *[f"- {i}" for i in items]]
    lines += ["", "| Series | Status | Last observation | Available | Age (days) |", "|---|---|---|---|---|"]
    for r in health.itertuples(index=False):
        lines.append(
            f"| {r.series_id} | {r.status} | {_cell(getattr(r, 'last_observation', None))} | "
            f"{_cell(getattr(r, 'last_available', None))} | {_cell(getattr(r, 'age_days', None))} |"
        )
    return "\n".join(lines) + "\n"
