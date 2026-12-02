"""Probabilistic, threshold and event-level evaluation metrics."""

from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score


def _safe(fn, y, p):
    return float(fn(y, p)) if len(np.unique(y)) == 2 else float("nan")


def probabilistic(y: np.ndarray, p: np.ndarray, p_ref: np.ndarray | None = None) -> dict:
    out = {
        "n": int(len(y)),
        "positives": int(np.sum(y)),
        "roc_auc": _safe(roc_auc_score, y, p),
        "pr_auc": _safe(average_precision_score, y, p),
        "brier": float(brier_score_loss(y, p)) if len(y) else float("nan"),
    }
    if p_ref is not None and len(y):
        ref = brier_score_loss(y, p_ref)
        out["brier_skill"] = float(1 - out["brier"] / ref) if ref > 0 else float("nan")
    return out


def best_f1_threshold(y: np.ndarray, p: np.ndarray) -> float:
    """Threshold maximising F1 (used on the selection period only)."""
    best, best_t = -1.0, 0.5
    for t in np.unique(np.round(p, 4)):
        pred = p >= t
        tp = np.sum(pred & (y == 1))
        if tp == 0:
            continue
        prec, rec = tp / pred.sum(), tp / (y == 1).sum()
        f1 = 2 * prec * rec / (prec + rec)
        if f1 > best:
            best, best_t = f1, float(t)
    return best_t


def threshold(y: np.ndarray, p: np.ndarray, t: float) -> dict:
    pred = p >= t
    tp = int(np.sum(pred & (y == 1)))
    fp = int(np.sum(pred & (y == 0)))
    fn = int(np.sum(~pred & (y == 1)))
    return {
        "threshold": t,
        "precision": tp / (tp + fp) if tp + fp else float("nan"),
        "recall": tp / (tp + fn) if tp + fn else float("nan"),
        "alarm_months": int(pred.sum()),
        "false_alarm_months": fp,
    }


def calibration_table(y: np.ndarray, p: np.ndarray, bins: int = 5) -> pd.DataFrame:
    edges = np.linspace(0, 1, bins + 1)
    idx = np.clip(np.digitize(p, edges[1:-1]), 0, bins - 1)
    rows = []
    for b in range(bins):
        m = idx == b
        rows.append(
            {
                "bin": f"{edges[b]:.1f}-{edges[b + 1]:.1f}",
                "n": int(m.sum()),
                "mean_predicted": float(p[m].mean()) if m.any() else np.nan,
                "observed_rate": float(y[m].mean()) if m.any() else np.nan,
            }
        )
    return pd.DataFrame(rows)


def events(preds: pd.DataFrame, onsets: list[pd.Period], h: int, t: float) -> pd.DataFrame:
    """Event-level detection: an onset is detected if any forecast in the h months before it alarms.

    `preds` has columns asof (month-end) and p, restricted to the evaluation period.
    """
    pm = preds.assign(m=pd.PeriodIndex(preds["asof"], freq="M")).set_index("m")["p"]
    rows = []
    for o in onsets:
        window = pm[(pm.index >= o - h) & (pm.index < o)]
        if window.empty:
            continue
        alarms = window[window >= t]
        rows.append(
            {
                "onset": str(o),
                "detected": bool(len(alarms)),
                "first_alarm": str(alarms.index[0]) if len(alarms) else None,
                "lead_months": int((o - alarms.index[0]).n) if len(alarms) else None,
                "max_p_before": float(window.max()),
            }
        )
    return pd.DataFrame(rows)


def false_alarm_episodes(preds: pd.DataFrame, y_col: str, t: float) -> pd.DataFrame:
    """Consecutive runs of alarm months whose own label is 0 (no onset within the horizon)."""
    d = preds.sort_values("asof")
    fa = d[(d["p"] >= t) & (d[y_col] == 0)]
    if fa.empty:
        return pd.DataFrame(columns=["from", "to", "months", "max_p"])
    m = pd.PeriodIndex(fa["asof"], freq="M")
    groups = np.cumsum(np.r_[1, np.diff(m.asi8) > 1])
    out = []
    for g in np.unique(groups):
        sel = groups == g
        out.append(
            {
                "from": str(m[sel][0]),
                "to": str(m[sel][-1]),
                "months": int(sel.sum()),
                "max_p": float(fa["p"][sel].max()),
            }
        )
    return pd.DataFrame(out)
