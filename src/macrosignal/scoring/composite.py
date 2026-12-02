"""Transparent category-weighted composite risk score (0-100).

The score is a *relative* measure of how unusual current conditions are versus each indicator's own
history. It is NOT a probability of crisis, and the bands are provisional display conventions.

  indicator risk r_i  = 100 * max(0, 2q_i - 1)    q_i = direction-adjusted expanding percentile
  category score C_c  = sum_i w_i r_i / sum_i w_i  over usable indicators in category c
  composite S         = sum_c W_c C_c / sum_c W_c  over categories with >= 1 usable indicator
  contribution_i      = (W_c / sum W) * (w_i / sum_c w) * r_i, so sum_i contribution_i == S
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from macrosignal.config import Registry, Settings


def indicator_status(row: pd.Series, settings: Settings) -> str:
    """ok | stale | missing | insufficient_history."""
    if pd.isna(row.get("observation_month")) or pd.isna(row.get("signal")):
        return "missing"
    last = row.get("last_available")
    if pd.isna(last):
        return "missing"
    asof = pd.Timestamp(row["asof"])
    max_age = settings.staleness_days[row["frequency"]]
    if (asof - pd.Timestamp(last)).days > max_age:
        return "stale"
    # the signal itself may lag its inputs (e.g. a missing input month breaks a YoY change)
    sig_month = row.get("signal_month")
    if pd.notna(sig_month):
        sig_end = pd.Timestamp(sig_month) + pd.offsets.MonthEnd(0)
        if (asof - sig_end).days > max_age + 31:
            return "stale"
    if pd.isna(row.get("risk")):
        return "insufficient_history"
    return "ok"


def score_asof(feats: pd.DataFrame, registry: Registry, settings: Settings) -> tuple[dict, pd.DataFrame]:
    """Score one as-of date. `feats` holds that date's rows from the feature panel."""
    asof = pd.Timestamp(feats["asof"].iloc[0])
    inds = registry.active_indicators
    cats = registry.enabled_categories
    f = feats.set_index("indicator_id")

    contrib_rows = []
    for iid, ind in inds.items():
        row = f.loc[iid] if iid in f.index else pd.Series({"asof": asof})
        row = row.copy()
        row["asof"] = asof
        if "frequency" not in row or pd.isna(row.get("frequency")):
            row["frequency"] = registry.raw_series[ind.inputs[0]].frequency
        status = indicator_status(row, settings)
        contrib_rows.append(
            {
                "asof": asof,
                "indicator_id": iid,
                "category": ind.category,
                "weight": ind.weight,
                "critical": ind.critical,
                "status": status,
                "risk": float(row["risk"]) if status == "ok" else np.nan,
                "percentile": float(row.get("percentile", np.nan)) if status == "ok" else np.nan,
            }
        )
    c = pd.DataFrame(contrib_rows)
    usable = c["status"] == "ok"

    cat_scores: dict[str, float] = {}
    for cid in cats:
        sel = usable & (c["category"] == cid)
        if sel.any():
            cat_scores[cid] = float(np.average(c.loc[sel, "risk"], weights=c.loc[sel, "weight"]))
    total_w = sum(cats[cid].weight for cid in cat_scores)

    c["contribution"] = 0.0
    for cid, _cs in cat_scores.items():
        sel = usable & (c["category"] == cid)
        share = cats[cid].weight / total_w
        c.loc[sel, "contribution"] = share * c.loc[sel, "weight"] / c.loc[sel, "weight"].sum() * c.loc[sel, "risk"]
    composite = float(c["contribution"].sum()) if cat_scores else np.nan

    reasons = []
    if len(cat_scores) < settings.scoring.min_category_coverage:
        reasons.append(f"only {len(cat_scores)} of {len(cats)} categories have usable data")
    weight_cov = float(c.loc[usable, "weight"].sum() / c["weight"].sum())
    if weight_cov < settings.scoring.min_weight_coverage:
        reasons.append(f"indicator coverage {weight_cov:.0%} below {settings.scoring.min_weight_coverage:.0%}")
    bad_crit = c[(c["critical"]) & ~usable]
    for _, r in bad_crit.iterrows():
        reasons.append(f"critical indicator {r['indicator_id']} is {r['status']}")

    sys_ids = registry.systemic_ids
    sys_rows = c[c["indicator_id"].isin(sys_ids) & usable]
    systemic = float(sys_rows["risk"].mean()) if len(sys_rows) else np.nan
    systemic_reliable = len(sys_rows) >= max(1, int(np.ceil(0.75 * len(sys_ids))))

    summary = {
        "asof": asof,
        "composite": composite,
        "band": settings.scoring.band_for(composite) if not np.isnan(composite) else None,
        "reliable": not reasons and not np.isnan(composite),
        "reliability_notes": "; ".join(reasons),
        "weight_coverage": weight_cov,
        "categories_used": len(cat_scores),
        "systemic_stress": systemic,
        "systemic_reliable": systemic_reliable,
        "data_mode": registry.mode,  # open | restricted; the app never shows scores built in the other mode
        **{f"cat_{cid}": cat_scores.get(cid, np.nan) for cid in cats},
    }
    return summary, c


def score_panel(features: pd.DataFrame, registry: Registry, settings: Settings) -> tuple[pd.DataFrame, pd.DataFrame]:
    summaries, contribs = [], []
    for _, g in features.groupby("asof", sort=True):
        s, c = score_asof(g, registry, settings)
        summaries.append(s)
        contribs.append(c)
    return pd.DataFrame(summaries), pd.concat(contribs, ignore_index=True)
