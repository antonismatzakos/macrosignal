from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from state import AppState
from ui import CATEGORY_COLOR, add_recessions, banner, base_layout, recession_caption, setup_page


def render(state: AppState) -> None:
    setup_page(state)
    st.title("Explainability")
    banner(
        "The composite score is an additive, fully transparent formula, so every point can be attributed exactly to an "
        "indicator. Logistic-regression coefficients and SHAP explanations will appear here once predictive models pass "
        "validation (Phase 3). Contributions describe <b>association with historically unusual readings</b>, not causation.",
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
