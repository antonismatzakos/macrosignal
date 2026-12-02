from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from state import AppState, selection_years
from ui import CATEGORY_COLOR, add_recessions, banner, base_layout, recession_caption, setup_page


def render(state: AppState) -> None:
    setup_page(state)
    st.title("Explainability")
    banner(
        "The composite score is an additive, fully transparent formula, so every point can be attributed exactly to an "
        "indicator. Recession-model coefficients and SHAP values are further down. Contributions describe <b>association with historically unusual readings</b>, not causation.",
        "info",
    )
    reg = state.registry
    names = {k: v.name for k, v in reg.indicators.items()}
    c = state.contributions.copy()
    c["asof"] = pd.to_datetime(c["asof"])
    dates = sorted(c["asof"].unique())
    pick = st.select_slider(
        "As-of date", options=dates, value=dates[-1], format_func=lambda d: pd.Timestamp(d).strftime("%Y-%m-%d")
    )
    now = c[c["asof"] == pick].sort_values("contribution")

    fig = go.Figure(
        go.Bar(
            y=now["indicator_id"].map(names),
            x=now["contribution"],
            orientation="h",
            marker=dict(color=[CATEGORY_COLOR[x] for x in now["category"]], cornerradius=4),
            customdata=now[["risk", "status"]].to_numpy(),
            hovertemplate="%{y}<br>%{x:.1f} points<br>indicator risk %{customdata[0]:.0f}, %{customdata[1]}<extra></extra>",
        )
    )
    base_layout(
        fig, 420, f"Indicator contributions to the composite on {pd.Timestamp(pick):%Y-%m-%d} (sum = composite)"
    )
    st.plotly_chart(fig, width="stretch")
    st.caption(
        "Bar colour = category (see legend below). Indicators with status other than 'ok' contribute zero and lower coverage."
    )

    cat = c.groupby(["asof", "category"])["contribution"].sum().unstack().fillna(0)
    fig = go.Figure()
    for cid in cat.columns:
        fig.add_scatter(
            x=cat.index,
            y=cat[cid],
            name=reg.categories[cid].name,
            stackgroup="one",
            mode="lines",
            line=dict(width=0.5, color=CATEGORY_COLOR[cid]),
        )
    add_recessions(fig, state, cat.index.min())
    base_layout(fig, 380, "Composite decomposed by category over time", [0, 100])
    st.plotly_chart(fig, width="stretch")
    recession_caption()
    model_section(state)


FEATURE_LABELS = {
    "YC_10Y3M.signal": "10y-3m spread",
    "YC_10Y3M.breach_months_24m": "Months inverted (last 24)",
    "REAL_FFR.signal": "Real fed funds rate",
    "BAA_SPREAD.signal": "Baa spread",
    "BAA_SPREAD.change_6m": "Baa spread, 6m change",
    "NFCI.signal": "NFCI",
    "SAHM.signal": "Sahm rule",
    "ICSA.signal": "Claims YoY %",
    "PAYEMS.signal": "Payrolls 3m ann. %",
    "INDPRO.signal": "Industrial production YoY %",
    "PERMIT.signal": "Permits YoY %",
}


def model_section(state: AppState) -> None:
    st.divider()
    st.header("Recession-onset models")
    if state.models is None:
        st.info(state.model_note or "No model artefacts yet.")
        return
    metrics, _, expl = state.models
    sel_years, _ = selection_years(metrics["protocol"])
    banner(
        "See the backtesting page for whether these models passed the pre-registered test; either way they are "
        "experimental. Coefficients and SHAP values show what the fitted model leans on, "
        "which is statistical association in a handful of past recessions, <b>not causation</b>.",
        "info",
    )
    h = st.radio("Horizon (months)", list(metrics["horizons"]), horizontal=True, key="expl_h")
    e = expl[expl["horizon"] == int(h)].copy()
    e["label"] = e["feature"].map(FEATURE_LABELS).fillna(e["feature"])
    best = metrics["horizons"][h]["choices"]["best_logistic"]

    a, b = st.columns(2)
    with a:
        co = e[(e["kind"] == "coefficient_std") & (e["model"] == best)].sort_values("value")
        fig = go.Figure(
            go.Bar(
                y=co["label"],
                x=co["value"],
                orientation="h",
                marker=dict(color=["#eb6263" if v > 0 else "#338ced" for v in co["value"]], cornerradius=4),
                hovertemplate="%{y}: %{x:.2f}<extra></extra>",
            )
        )
        base_layout(fig, 420, f"Logistic coefficients (per 1 s.d., C={best.removeprefix('logistic_C')})")
        st.plotly_chart(fig, width="stretch")
        st.caption(
            "Positive (red) raises the log-odds of a recession starting; negative (blue) lowers it. Fitted on all labels known today."
        )
    with b:
        sh = e[(e["kind"] == "mean_abs_contribution") & (e["model"] == "lightgbm")].sort_values("value")
        if len(sh):
            fig = go.Figure(
                go.Bar(
                    y=sh["label"],
                    x=sh["value"],
                    orientation="h",
                    marker=dict(color="#9887ef", cornerradius=4),
                    hovertemplate="%{y}: %{x:.3f}<extra></extra>",
                )
            )
            base_layout(fig, 420, "LightGBM mean |SHAP| (log-odds, exact TreeSHAP)")
            st.plotly_chart(fig, width="stretch")
            adm = metrics["horizons"][h]["choices"]["lightgbm_admitted"]
            st.caption(
                f"LightGBM was admitted (beat the logistic model on {sel_years})."
                if adm
                else f"LightGBM was not admitted: it did not beat the logistic model on {sel_years}. Shown for transparency."
            )
    lt = e[(e["kind"] == "latest_contribution") & (e["model"] == best)].sort_values("value")
    if len(lt):
        fig = go.Figure(
            go.Bar(
                y=lt["label"],
                x=lt["value"],
                orientation="h",
                marker=dict(color=["#eb6263" if v > 0 else "#338ced" for v in lt["value"]], cornerradius=4),
                hovertemplate="%{y}: %{x:+.2f}<extra></extra>",
            )
        )
        base_layout(
            fig, 380, f"Latest month: contribution of each feature to the log-odds ({metrics['live'][h]['asof']})"
        )
        st.plotly_chart(fig, width="stretch")
