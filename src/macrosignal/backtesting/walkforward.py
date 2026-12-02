"""Expanding-window walk-forward backtest for recession-onset models (protocol in PLAN.md).

For every refit date T (each January from eval_start) a model is trained only on rows whose
features were point-in-time at their own date and whose labels were knowable at T. It then
predicts each month-end until the next refit. Choices (logistic C, thresholds, LightGBM admission,
selected model) use the selection period only; the final test period is never used for any choice.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass

import numpy as np
import pandas as pd

from macrosignal.backtesting import metrics as M
from macrosignal.config import ModelSettings, Settings
from macrosignal.logging_utils import get_logger, log
from macrosignal.models.candidates import GBM, EventRate, Logit, lightgbm_available
from macrosignal.models.targets import (
    announcement_dates,
    build_targets,
    label_usable,
    onset_months,
    recession_months,
)

logger = get_logger(__name__)

# Bump when the evaluation logic changes so the app ignores artefacts made by older code.
# 2: horizon purge before the selection/test split, confirmed test labels, one period per onset.
PROTOCOL_REVISION = 2


def design_matrix(features: pd.DataFrame, cols: list[str]) -> pd.DataFrame:
    """Wide matrix (month-end as-of dates x '<indicator>.<column>') from the long feature panel."""
    f = features.copy()
    f["asof"] = pd.to_datetime(f["asof"])
    f = f[f["asof"].dt.is_month_end]
    out = {}
    for c in cols:
        iid, col = c.split(".", 1)
        s = f.loc[f["indicator_id"] == iid].set_index("asof")[col]
        out[c] = pd.to_numeric(s, errors="coerce")
    return pd.DataFrame(out).sort_index()


class BacktestError(RuntimeError):
    """The backtest cannot produce an evaluation (no predictions, or nothing to choose on)."""


def assign_periods(
    P: pd.DataFrame, sel_end: pd.Timestamp, last_asof: pd.Timestamp, announced, ms: ModelSettings
) -> pd.DataFrame:
    """Label each prediction selection / purged / test / live.

    - selection: forecast date <= selection_end AND its whole horizon ends by selection_end, so no
      choice ever sees a label decided by final-test outcomes (horizon-length purge).
    - purged: forecast date <= selection_end but the horizon reaches into the final period; used
      neither for choices nor for the final test.
    - test: after selection_end and the label is confirmed as of the latest data, by the same rule
      used for training labels (t+h+confirmation months have passed, or the onset was announced).
    - live: outcome not yet observable or not yet confirmed; never scored.
    """
    P = P.copy()
    m = P["asof"].dt.to_period("M")
    end_m = sel_end.to_period("M")
    confirm_at = last_asof
    confirmed = np.array(
        [
            pd.notna(y)
            and label_usable(
                t, h, int(y), o if pd.notna(o) else None, confirm_at, announced, ms.label_confirmation_months
            )
            for t, h, y, o in zip(P["asof"], P["horizon"], P["y"], P["onset_month"], strict=True)
        ],
        dtype=bool,
    )
    horizon_end = np.array([mm + int(h) for mm, h in zip(m, P["horizon"], strict=True)])
    in_sel = (P["asof"] <= sel_end).to_numpy()
    P["period"] = np.select(
        [
            in_sel & (horizon_end <= end_m) & confirmed,
            in_sel,
            ~in_sel & confirmed,
        ],
        ["selection", "purged", "test"],
        default="live",
    )
    return P


@dataclass
class BacktestResult:
    predictions: pd.DataFrame
    metrics: dict
    explanations: pd.DataFrame
    version: str


def _candidates(ms: ModelSettings) -> list:
    feats = ms.features
    cands: list = [EventRate(), Logit([ms.yield_curve_feature], C=100.0, name="yield_curve_logit")]
    cands += [Logit(feats, C=c, name=f"logistic_C{c:g}") for c in ms.logistic_C_grid]
    if lightgbm_available():
        cands.append(GBM(feats, ms.lightgbm))
    return cands


def _training_rows(data: pd.DataFrame, h: int, T: pd.Timestamp, announced, ms: ModelSettings) -> pd.DataFrame:
    tr = data[(data.index < T) & data[f"onset_{h}"].notna() & ~data["in_recession"].astype(bool)]
    tr = tr.dropna(subset=ms.features)
    ok = [
        label_usable(t, h, int(r[f"onset_{h}"]), r[f"onset_month_{h}"], T, announced, ms.label_confirmation_months)
        for t, r in tr.iterrows()
    ]
    return tr[np.array(ok, dtype=bool)] if len(tr) else tr


def run_backtest(
    features: pd.DataFrame,
    scores: pd.DataFrame | None,
    observations: pd.DataFrame,
    settings: Settings,
    ms: ModelSettings,
) -> BacktestResult:
    X = design_matrix(features, ms.features)
    rec = recession_months(observations)
    onsets = onset_months(rec)
    announced = announcement_dates(onsets, settings, ms.pre1980_announcement_lag_months)
    tg = build_targets(X.index, rec, ms.horizons).set_index("asof")
    data = X.join(tg)
    data["in_recession"] = data["in_recession"].fillna(False).astype(bool)
    if scores is not None:
        sc = scores.copy()
        sc["asof"] = pd.to_datetime(sc["asof"])
        data = data.join(sc.set_index("asof")["composite"])

    eval_start, sel_end = pd.Timestamp(ms.eval_start), pd.Timestamp(ms.selection_end)
    last_asof = data.index.max()
    refits = [d for d in data.index if d >= eval_start and d.month == ms.refit_month]
    if not refits or refits[0] != data.index[data.index >= eval_start][0]:
        refits = [data.index[data.index >= eval_start][0]] + refits

    preds = []
    for h in ms.horizons:
        for i, T in enumerate(refits):
            T_next = refits[i + 1] if i + 1 < len(refits) else last_asof + pd.Timedelta(days=1)
            block = data[(data.index >= T) & (data.index < T_next) & ~data["in_recession"]].dropna(subset=ms.features)
            if block.empty:
                continue
            tr = _training_rows(data, h, T, announced, ms)
            y = tr[f"onset_{h}"].astype(int).to_numpy()
            if y.sum() < ms.min_training_positives:
                log(logger, 20, "skip refit: too few positives", h=h, refit=str(T.date()), positives=int(y.sum()))
                continue
            for cand in _candidates(ms):
                cand.fit(tr, y)
                p = cand.predict_proba(block)
                for t, pv in zip(block.index, p, strict=True):
                    preds.append(
                        {
                            "asof": t,
                            "horizon": h,
                            "model": cand.name,
                            "p": float(pv),
                            "y": block.loc[t, f"onset_{h}"],
                            "onset_month": block.loc[t, f"onset_month_{h}"],
                            "refit": T,
                            "train_rows": len(tr),
                            "train_positives": int(y.sum()),
                        }
                    )
    if not preds:
        raise BacktestError(
            "no walk-forward predictions: every refit had too few known positives or no complete feature rows"
        )
    P = assign_periods(pd.DataFrame(preds), sel_end, last_asof, announced, ms)

    metrics: dict = {"horizons": {}}
    for h in ms.horizons:
        metrics["horizons"][str(h)] = _evaluate(P[P["horizon"] == h], data, onsets, h, ms)
    if "composite" in data.columns:
        metrics["band_validation"] = band_validation(data, settings, ms, announced, last_asof)
    explanations, live = _final_fit(data, announced, ms, metrics, last_asof)
    metrics["live"] = live
    metrics["protocol"] = {
        "eval_start": ms.eval_start,
        "selection_end": ms.selection_end,
        "features": ms.features,
        "data_mode": ms.data_mode,
        "trained_at": pd.Timestamp.now(tz="UTC").isoformat(timespec="seconds"),
        "last_asof": str(last_asof.date()),
        "data_vintage_mode": bool((observations["availability_method"] == "vintage").any()),
        "synthetic": bool(observations["is_synthetic"].any()),
        "acceptance": ms.acceptance,
        "revision": PROTOCOL_REVISION,
    }
    data_hash = hashlib.sha1(pd.util.hash_pandas_object(data, index=True).to_numpy().tobytes()).hexdigest()
    metrics["protocol"]["data_fingerprint"] = data_hash[:12]
    blob = json.dumps({"ms": ms.model_dump(), "last": str(last_asof.date()), "data": data_hash}, sort_keys=True)
    version = f"{pd.Timestamp.now(tz=None):%Y%m%d}-{hashlib.sha1(blob.encode()).hexdigest()[:8]}"
    metrics["version"] = version
    return BacktestResult(P, metrics, explanations, version)


def _confirmed_labels(data: pd.DataFrame, h: int, as_of: pd.Timestamp, announced, ms: ModelSettings) -> pd.Series:
    """onset_h where the label was confirmed by `as_of` (same rule as training labels), else NaN."""
    y = data[f"onset_{h}"]
    ok = [
        pd.notna(v)
        and label_usable(t, h, int(v), o if pd.notna(o) else None, as_of, announced, ms.label_confirmation_months)
        for t, v, o in zip(data.index, y, data[f"onset_month_{h}"], strict=True)
    ]
    return y.where(np.array(ok, dtype=bool))


def band_validation(
    data: pd.DataFrame, settings: Settings, ms: ModelSettings, announced, last_asof: pd.Timestamp
) -> list[dict]:
    """Descriptive: how often a recession started within h months, by composite band (expansion months).

    Only labels confirmed as of the latest data count, so recent provisional NBER zeros are excluded.
    """
    rows = []
    d = data[~data["in_recession"] & data["composite"].notna()]
    labels = {h: _confirmed_labels(d, h, last_asof, announced, ms) for h in ms.horizons}
    for b in settings.scoring.bands:
        mask = (d["composite"] >= b.lower) & ((d["composite"] < b.upper) | (b.upper == 100))
        row = {"band": b.name, "months": int(mask.sum())}
        for h in ms.horizons:
            y = labels[h][mask].dropna()
            row[f"onset_rate_{h}m"] = float(y.mean()) if len(y) else None
            row[f"onset_months_{h}m"] = int(y.sum()) if len(y) else 0
        rows.append(row)
    return rows


def _evaluate(P: pd.DataFrame, data: pd.DataFrame, onsets, h: int, ms: ModelSettings) -> dict:
    out: dict = {"models": {}}
    sel = P[P["period"] == "selection"]
    test = P[P["period"] == "test"]

    def piv(df):
        return df.pivot_table(index="asof", columns="model", values="p")

    sel_p, test_p = piv(sel), piv(test)
    y_sel = sel.groupby("asof")["y"].first().astype(int).reindex(sel_p.index).to_numpy()
    y_test = test.groupby("asof")["y"].first().astype(int).reindex(test_p.index).to_numpy()

    if sel_p.empty or "event_rate" not in sel_p.columns:
        raise BacktestError(f"h={h}: no selection-period predictions to make the pre-registered choices on")

    # --- choices on the selection period only ---
    briers = {m: M.brier_score_loss(y_sel, sel_p[m]) for m in sel_p.columns}
    logits = [m for m in sel_p.columns if m.startswith("logistic_C")]
    best_logit = min(logits, key=lambda m: briers[m])
    admitted = ["yield_curve_logit", best_logit]
    lgbm_admitted = "lightgbm" in briers and briers["lightgbm"] < briers[best_logit]
    if lgbm_admitted:
        admitted.append("lightgbm")
    selected = min(admitted, key=lambda m: briers[m])
    out["choices"] = {
        "selection_brier": {k: float(v) for k, v in briers.items()},
        "best_logistic": best_logit,
        "lightgbm_admitted": bool(lgbm_admitted),
        "selected_model": selected,
    }

    # each onset belongs to exactly one period: the one its first recession month falls in
    sel_end_m = pd.Period(ms.selection_end, "M")
    onset_sel = [o for o in onsets if pd.Period(ms.eval_start, "M") < o <= sel_end_m]
    onset_test = [
        o for o in onsets if o > sel_end_m and test_p.index.size and o <= pd.Period(test_p.index.max(), "M") + h
    ]

    for m in sel_p.columns:
        thr = M.best_f1_threshold(y_sel, sel_p[m].to_numpy()) if m != "event_rate" else float("nan")
        res = {}
        for name, pp, yy, ons, dfp in (
            ("selection", sel_p, y_sel, onset_sel, sel),
            ("test", test_p, y_test, onset_test, test),
        ):
            if m not in pp.columns or not len(yy):
                continue
            p = pp[m].to_numpy()
            r = M.probabilistic(yy, p, pp["event_rate"].to_numpy())
            if not np.isnan(thr):
                r.update(M.threshold(yy, p, thr))
                d = dfp[dfp["model"] == m][["asof", "p", "y"]]
                ev = M.events(d, ons, h, thr)
                r["events"] = ev.to_dict("records")
                r["events_detected"] = int(ev["detected"].sum()) if len(ev) else 0
                r["events_total"] = len(ev)
                r["mean_lead_months"] = (
                    float(ev["lead_months"].dropna().mean()) if len(ev) and ev["detected"].any() else None
                )
                r["false_alarm_episodes"] = M.false_alarm_episodes(d, "y", thr).to_dict("records")
            if name == "test":
                r["calibration"] = M.calibration_table(yy, p).to_dict("records")
            res[name] = r
        out["models"][m] = res

    # composite score as a non-probabilistic comparator (ranking only)
    if "composite" in data.columns:
        comp = {}
        for name, pp, yy in (("selection", sel_p, y_sel), ("test", test_p, y_test)):
            c = data["composite"].reindex(pp.index).to_numpy()
            ok = ~np.isnan(c)
            comp[name] = {
                "roc_auc": M._safe(M.roc_auc_score, yy[ok], c[ok]),
                "pr_auc": M._safe(M.average_precision_score, yy[ok], c[ok]),
            }
        out["composite_score"] = comp

    t = out["models"].get(selected, {}).get("test", {})
    acc = ms.acceptance
    out["acceptance"] = {
        "brier_skill": t.get("brier_skill"),
        "events_detected": t.get("events_detected"),
        "events_total": t.get("events_total"),
        "passed": bool(
            t.get("brier_skill") is not None
            and t["brier_skill"] > acc["min_brier_skill"]
            and (t.get("events_detected") or 0) >= acc["min_events_detected"]
        ),
    }
    return out


def _final_fit(data: pd.DataFrame, announced, ms: ModelSettings, metrics: dict, last_asof: pd.Timestamp):
    """Refit every admitted model on all labels known today and score the latest month."""
    latest = data.dropna(subset=ms.features)
    latest = latest[latest.index == latest.index.max()]
    live: dict = {}
    expl = []
    for h in ms.horizons:
        ch = metrics["horizons"][str(h)]["choices"]
        tr = _training_rows(data, h, last_asof, announced, ms)  # same cutoff as assign_periods
        y = tr[f"onset_{h}"].astype(int).to_numpy()
        live[str(h)] = {
            "asof": str(latest.index[0].date()) if len(latest) else None,
            "train_rows": len(tr),
            "train_positives": int(y.sum()),
            "models": {},
        }
        for cand in _candidates(ms):
            if cand.name not in ("event_rate", "yield_curve_logit", ch["best_logistic"], "lightgbm"):
                continue
            cand.fit(tr, y)
            if len(latest):
                live[str(h)]["models"][cand.name] = float(cand.predict_proba(latest)[0])
            if isinstance(cand, Logit) and cand.name == ch["best_logistic"]:
                for f, v in cand.coefficients().items():
                    expl.append(
                        {"horizon": h, "model": cand.name, "kind": "coefficient_std", "feature": f, "value": float(v)}
                    )
            if cand.name in ("lightgbm", ch["best_logistic"]) and hasattr(cand, "explain"):
                contrib = cand.explain(tr)
                for f, v in contrib.abs().mean().items():
                    expl.append(
                        {
                            "horizon": h,
                            "model": cand.name,
                            "kind": "mean_abs_contribution",
                            "feature": f,
                            "value": float(v),
                        }
                    )
                if len(latest):
                    for f, v in cand.explain(latest).iloc[0].items():
                        expl.append(
                            {
                                "horizon": h,
                                "model": cand.name,
                                "kind": "latest_contribution",
                                "feature": f,
                                "value": float(v),
                            }
                        )
        live[str(h)]["selected_model"] = ch["selected_model"]
    return pd.DataFrame(expl), live
