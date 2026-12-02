from __future__ import annotations

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from state import AppState, fmt_utc, recession_periods, selection_years
from ui import INK_2, add_recessions, banner, base_layout, recession_caption, setup_page

THRESHOLD = 40.0  # lower edge of the provisional "Elevated" band; NOT optimised on any data

NON_RECESSION_EPISODES = [
    ("1987 equity crash", "1987-10-31"),
    ("1998 LTCM / Russia", "1998-10-31"),
    ("2011 euro-area stress", "2011-09-30"),
    ("2015-16 energy / high-yield stress", "2016-02-29"),
    ("2018 Q4 sell-off", "2018-12-31"),
    ("2022 equity bear market", "2022-09-30"),
    ("2023 regional bank stress", "2023-03-31"),
]


def render(state: AppState) -> None:
    setup_page(state)
    st.title("Historical backtesting")
    tab1, tab2 = st.tabs(["Recession-onset models (walk-forward)", "Composite score (descriptive)"])
    with tab1:
        if state.models is None:
            banner(
                state.model_note
                or "No model backtest artefacts found. Run <code>python -m macrosignal backtest</code>.",
                "warn",
            )
        else:
            models_section(state)
    with tab2:
        descriptive_section(state)


def descriptive_section(state: AppState) -> None:
    banner(
        "A <b>descriptive</b> check of the composite score at the a-priori threshold of 40 (lower edge of 'Elevated'). "
        "Scores are point-in-time, but observations older than each series' first ALFRED vintage use revised data"
        + (", " if state.registry.include_restricted else ". ")
        + (
            "and NFCI/STLFSI4 histories before their vintages are publisher re-estimates. "
            if state.registry.include_restricted
            else ""
        )
        + "Treat it as optimistic.",
        "info",
    )
    s = state.scores.copy()
    s["asof"] = pd.to_datetime(s["asof"])
    s = s[s["asof"].dt.is_month_end].set_index("asof")
    comp = s["composite"]

    fig = go.Figure()
    fig.add_scatter(x=comp.index, y=comp, name="Composite", line=dict(color="#338ced", width=2))
    fig.add_hline(
        y=THRESHOLD,
        line=dict(color=INK_2, dash="dash", width=1),
        annotation_text="Elevated band (40)",
        annotation_font_color=INK_2,
    )
    add_recessions(fig, state, comp.index.min())
    base_layout(fig, 380, "Composite score vs NBER recessions", [0, 100])
    st.plotly_chart(fig, width="stretch")
    recession_caption()

    st.subheader("Recession episodes")
    rows = []
    for start, _end in recession_periods(state):
        if start < comp.index.min() + pd.DateOffset(months=24):
            continue
        pre = comp.loc[start - pd.DateOffset(months=24) : start - pd.DateOffset(days=1)]
        crossing = pre[pre >= THRESHOLD]
        rows.append(
            {
                "Recession start": start.strftime("%Y-%m"),
                "Score at start": round(comp.asof(start), 1),
                "Max score, 12m before": round(pre.loc[start - pd.DateOffset(months=12) :].max(), 1),
                "First month ≥ 40 in prior 24m": crossing.index[0].strftime("%Y-%m")
                if len(crossing)
                else "none (missed)",
                "Lead (months)": int(round((start - crossing.index[0]).days / 30.44)) if len(crossing) else None,
                "Reliable at start": bool(s["reliable"].asof(start)),
            }
        )
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
    st.caption(
        "A crossing up to 24 months before a recession counts as a warning. A recession with no crossing is a missed event. "
        "There are only about 8 recessions since 1960; any statistic over so few independent events is very uncertain."
    )

    st.subheader("False alarms (score ≥ 40 with no recession starting within 24 months)")
    rec_flag = pd.Series(0, index=comp.index)
    starts = [a for a, _ in recession_periods(state)]
    for a, b in recession_periods(state):
        rec_flag.loc[a:b] = 1
    alarm = (comp >= THRESHOLD) & (rec_flag == 0)
    false = []
    for d in alarm[alarm].index:
        if not any(d < st_ <= d + pd.DateOffset(months=24) for st_ in starts):
            false.append(d)
    if false:
        # group consecutive months into episodes
        eps, cur = [], [false[0]]
        for d in false[1:]:
            if (d - cur[-1]).days <= 62:
                cur.append(d)
            else:
                eps.append(cur)
                cur = [d]
        eps.append(cur)
        st.dataframe(
            pd.DataFrame(
                {
                    "From": [e[0].strftime("%Y-%m") for e in eps],
                    "To": [e[-1].strftime("%Y-%m") for e in eps],
                    "Months": [len(e) for e in eps],
                    "Peak score": [round(comp.loc[e].max(), 1) for e in eps],
                }
            ),
            hide_index=True,
            width="stretch",
        )
    else:
        st.write("None.")
    n_exp = int((rec_flag == 0).sum())
    st.caption(
        f"{len(false)} of {n_exp} expansion months ({len(false) / max(n_exp, 1):.0%}) were false-alarm months at this threshold."
    )

    st.subheader("Market and banking stress episodes (not recessions)")
    st.dataframe(
        pd.DataFrame(
            {
                "Episode": [e for e, _ in NON_RECESSION_EPISODES],
                "Month": [d[:7] for _, d in NON_RECESSION_EPISODES],
                "Composite": [
                    round(comp.asof(pd.Timestamp(d)), 1) if pd.Timestamp(d) >= comp.index.min() else np.nan
                    for _, d in NON_RECESSION_EPISODES
                ],
                "Systemic stress": [
                    round(s["systemic_stress"].asof(pd.Timestamp(d)), 1)
                    if pd.Timestamp(d) >= comp.index.min() and bool(s["systemic_reliable"].asof(pd.Timestamp(d)))
                    else np.nan  # blank where too few of its indicators had data (shown as unreliable)
                    for _, d in NON_RECESSION_EPISODES
                ],
            }
        ),
        hide_index=True,
        width="stretch",
    )
    st.caption(
        "These are equity-market or financial-stress events, not NBER recessions. Systemic stress is blank where too few "
        "of its indicators had data at the time. A high systemic stress score here is "
        "the intended behaviour; it must not be read as a recession call."
        + (
            ""
            if state.registry.include_restricted
            else " In open-data mode the stress score is built from bond and funding markets (no equity volatility), "
            "so it reacts less to equity-led episodes such as 2011 and March 2020 than to rate shocks."
        )
    )


MODEL_LABELS = {
    "event_rate": "Event-rate baseline",
    "yield_curve_logit": "Yield-curve logit",
    "lightgbm": "LightGBM",
}


def _needed(proto: dict) -> str:
    a = proto.get("acceptance") or {}
    if not a:
        return "acceptance thresholds not recorded"
    return f"needed skill > {a['min_brier_skill']:g} and at least {a['min_events_detected']} detected"


def _onsets(H: dict, sel: str, period: str) -> str:
    ev = [e["onset"][:4] for e in H["models"].get(sel, {}).get(period, {}).get("events", [])]
    return f"{len(ev)} recession{'s' if len(ev) != 1 else ''}" + (f" ({', '.join(ev)})" if ev else "")


def _fmt(x, spec: str) -> str:
    return "n/a" if x is None or x != x else format(x, spec)


def _label(m: str) -> str:
    if m.startswith("logistic_C"):
        return f"Regularised logistic (C={m.removeprefix('logistic_C')})"
    return MODEL_LABELS.get(m, m)


def models_section(state: AppState) -> None:
    metrics, preds, _ = state.models
    proto = metrics["protocol"]
    sel_years, test_start = selection_years(proto)
    hz = st.radio(
        "Horizon",
        list(metrics["horizons"]),
        format_func=lambda h: f"Recession starts within {h} months",
        horizontal=True,
    )
    H = metrics["horizons"][hz]
    ch, acc = H["choices"], H["acceptance"]
    sel = ch["selected_model"]
    verdict = (
        "<b>Passed</b> the pre-registered acceptance test"
        if acc["passed"]
        else "<b>Failed</b> the pre-registered acceptance test, so no probability is shown on the Overview"
    )
    if state.model_note:
        st.caption(state.model_note)
    if proto.get("synthetic"):
        banner("<b>These results come from SYNTHETIC data and say nothing about real recessions.</b>", "synth")
    banner(
        f"Selected on {sel_years} data only: <b>{_label(sel)}</b>. {verdict} "
        f"(final test {test_start}+: Brier skill vs event rate {_fmt(acc['brier_skill'], '+.2f')}, "
        f"recessions detected {acc['events_detected']}/{acc['events_total']}; {_needed(proto)}). "
        f"Walk-forward, expanding window, refit each January, labels used only once NBER had announced them. "
        f"Trained {fmt_utc(proto.get('trained_at'))}, version {metrics['version']}.",
        "info" if acc["passed"] else "warn",
    )

    models = [m for m in H["models"] if m != "event_rate"]
    default = models.index(sel) if sel in models else 0
    m = st.selectbox("Model", models, index=default, format_func=_label)
    d = preds[(preds["horizon"] == int(hz)) & (preds["model"] == m)].copy()
    d["asof"] = pd.to_datetime(d["asof"])
    thr = H["models"][m].get("selection", {}).get("threshold")
    # break the line over recession months (not forecast in the onset task)
    full = pd.date_range(d["asof"].min(), d["asof"].max(), freq="ME")
    d = d.set_index("asof").reindex(full).rename_axis("asof").reset_index()

    fig = go.Figure()
    fig.add_scatter(x=d["asof"], y=d["p"], name=_label(m), line=dict(color="#338ced", width=2))
    base = preds[(preds["horizon"] == int(hz)) & (preds["model"] == "event_rate")]
    fig.add_scatter(
        x=pd.to_datetime(base["asof"]),
        y=base["p"],
        name="Event-rate baseline",
        line=dict(color=INK_2, width=1, dash="dot"),
    )
    if thr is not None:
        fig.add_hline(
            y=thr,
            line=dict(color=INK_2, dash="dash", width=1),
            annotation_text=f"alarm threshold {thr:.2f} (set on {sel_years})",
            annotation_font_color=INK_2,
        )
    fig.add_vline(x=pd.Timestamp(proto["selection_end"]), line=dict(color=INK_2, width=1))
    fig.add_annotation(
        x=pd.Timestamp(proto["selection_end"]),
        y=1.02,
        text="selection | final test",
        showarrow=False,
        font=dict(color=INK_2, size=11),
        yref="paper",
    )
    add_recessions(fig, state, d["asof"].min())
    base_layout(fig, 400, f"Out-of-sample probability of a recession starting within {hz} months", [0, 1])
    st.plotly_chart(fig, width="stretch")
    recession_caption()
    st.caption("Recession months themselves are not forecast (onset task). Probabilities are not recalibrated.")

    st.subheader("Model comparison")
    rows = []
    for name, r in H["models"].items():
        for per in ("selection", "test"):
            x = r.get(per)
            if not x:
                continue
            rows.append(
                {
                    "Model": _label(name),
                    "Period": f"{sel_years} (selection)" if per == "selection" else f"{test_start}+ (final test)",
                    "ROC-AUC": x.get("roc_auc"),
                    "PR-AUC": x.get("pr_auc"),
                    "Brier": x.get("brier"),
                    "Brier skill": x.get("brier_skill"),
                    "Precision": x.get("precision"),
                    "Recall": x.get("recall"),
                    "Recessions detected": f"{x['events_detected']}/{x['events_total']}" if "events_total" in x else "",
                    "Mean lead (m)": x.get("mean_lead_months"),
                    "False-alarm months": x.get("false_alarm_months"),
                }
            )
    st.dataframe(pd.DataFrame(rows).round(3), hide_index=True, width="stretch")
    comp = H.get("composite_score", {})
    if comp:
        st.caption(
            f"Composite risk score as a ranking signal for the same target: ROC-AUC "
            f"{_fmt(comp.get('selection', {}).get('roc_auc'), '.2f')} (selection), "
            f"{_fmt(comp.get('test', {}).get('roc_auc'), '.2f')} (final test). Selection-period statistics rest on "
            f"{_onsets(H, sel, 'selection')}; the final test has {_onsets(H, sel, 'test')}."
        )

    a, b = st.columns(2)
    with a:
        st.subheader("Recessions: detected or missed")
        ev = []
        for per in ("selection", "test"):
            for e in H["models"][m].get(per, {}).get("events", []):
                ev.append(
                    {
                        "Recession start": e["onset"],
                        "Detected": e["detected"],
                        "First alarm": e["first_alarm"],
                        "Lead (months)": e["lead_months"],
                        "Max p before": round(e["max_p_before"], 2),
                    }
                )
        st.dataframe(pd.DataFrame(ev), hide_index=True, width="stretch")
    with b:
        st.subheader("False alarms (final test)")
        fa = pd.DataFrame(H["models"][m].get("test", {}).get("false_alarm_episodes", []))
        if len(fa):
            fa.columns = ["From", "To", "Months", "Max p"]
            st.dataframe(fa.round(2), hide_index=True, width="stretch")
        else:
            st.write("None.")

    cal = pd.DataFrame(H["models"][m].get("test", {}).get("calibration", []))
    if len(cal):
        st.subheader("Calibration (final test)")
        fig = go.Figure()
        fig.add_scatter(
            x=[0, 1], y=[0, 1], mode="lines", line=dict(color=INK_2, dash="dot", width=1), name="Perfect calibration"
        )
        c = cal.dropna()
        fig.add_scatter(
            x=c["mean_predicted"],
            y=c["observed_rate"],
            mode="lines+markers",
            marker=dict(size=9 + 0 * c["n"]),
            line=dict(color="#338ced", width=2),
            name=_label(m),
            customdata=c["n"],
            hovertemplate="predicted %{x:.2f}<br>observed %{y:.2f}<br>n=%{customdata}<extra></extra>",
        )
        base_layout(fig, 340, None, [0, 1])
        fig.update_xaxes(range=[0, 1], title=dict(text="Mean predicted probability", font=dict(color=INK_2)))
        fig.update_yaxes(title=dict(text="Observed onset rate", font=dict(color=INK_2)))
        st.plotly_chart(fig, width="stretch")
        st.dataframe(cal.round(3), hide_index=True, width="stretch")

    bands = metrics.get("band_validation")
    if bands:
        st.subheader("Do the composite risk bands mean anything? (descriptive, all expansion months)")
        st.dataframe(pd.DataFrame(bands).round(3), hide_index=True, width="stretch")
        st.caption(
            "Share of expansion months followed by a recession start within 6 or 12 months, by provisional band. "
            "Bands are reported, not re-tuned: changing them on this full-sample table would be in-sample fitting."
        )
