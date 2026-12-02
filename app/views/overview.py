from __future__ import annotations

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from state import AppState, fmt_utc
from ui import (
    BAND_STYLE,
    CATEGORY_COLOR,
    INK_2,
    add_recessions,
    band_badge,
    banner,
    base_layout,
    card,
    recession_caption,
    setup_page,
)

SHORT_NAMES = {
    "CORP_SPREAD": "HQM corporate spread",
    "FUNDING_SPREAD": "CP funding spread",
    "TSY_VOL": "Treasury volatility",
    "NFCI": "NFCI",
    "STLFSI4": "STLFSI4",
    "BAA_SPREAD": "Baa spread",
    "VIX": "VIX",
}


def render(state: AppState) -> None:
    setup_page(state)
    st.title("Overview")
    s = state.scores.copy()
    s["asof"] = pd.to_datetime(s["asof"])
    latest = s.iloc[-1]
    c = state.contributions
    c_now = c[pd.to_datetime(c["asof"]) == latest["asof"]].copy()
    names = {k: v.name for k, v in state.registry.indicators.items()}

    if not latest["reliable"]:
        banner(f"<b>Score flagged unreliable:</b> {latest['reliability_notes']}", "warn")

    k1, k2, k3, k4 = st.columns(4)
    with k1:
        card(
            "Composite risk score",
            f"{latest['composite']:.0f}<span style='font-size:1rem;color:{INK_2}'> / 100</span>",
            f"{band_badge(latest['band'])} · as of {latest['asof']:%d %b %Y}<br>Relative index, not a probability",
        )
    with k2:
        prev = s[s["asof"] <= latest["asof"] - pd.DateOffset(months=3)]
        delta = latest["composite"] - prev["composite"].iloc[-1] if len(prev) else np.nan
        card(
            "Systemic stress score",
            f"{latest['systemic_stress']:.0f}" if pd.notna(latest["systemic_stress"]) else "n/a",
            "Indicator-based ("
            + ", ".join(SHORT_NAMES.get(i, i) for i in state.registry.systemic_ids)
            + "). Not a banking-crisis probability."
            + ("" if latest["systemic_reliable"] else " <b>Unreliable: low coverage.</b>"),
        )
        st.caption(f"Composite change over 3 months: {delta:+.1f} points" if pd.notna(delta) else "")
    with k3:
        _recession_card(state)
    with k4:
        card("Equity crash probability", "Disabled", "No licensed long equity history configured (see Methodology).")

    st.markdown("")
    left, right = st.columns([3, 2])
    with left:
        fig = go.Figure()
        for b in state.settings.scoring.bands:
            fig.add_hrect(
                y0=b.lower, y1=b.upper, fillcolor=BAND_STYLE[b.name][0], opacity=0.05, line_width=0, layer="below"
            )
        rel = s["reliable"].astype(bool)
        fig.add_scatter(
            x=s["asof"], y=s["composite"].where(rel), name="Composite (reliable)", line=dict(color="#338ced", width=2)
        )
        fig.add_scatter(
            x=s["asof"],
            y=s["composite"].where(~rel),
            name="Composite (unreliable coverage)",
            line=dict(color=INK_2, width=1.5, dash="dot"),
        )
        add_recessions(fig, state, s["asof"].min())
        base_layout(fig, 380, "Composite risk score history (point-in-time)", [0, 100])
        st.plotly_chart(fig, width="stretch")
        recession_caption()
    with right:
        cats = state.registry.enabled_categories
        vals = [latest.get(f"cat_{cid}", np.nan) for cid in cats]
        fig = go.Figure(
            go.Bar(
                y=[cats[c_].name for c_ in cats],
                x=vals,
                orientation="h",
                marker=dict(color=[CATEGORY_COLOR[c_] for c_ in cats], cornerradius=4),
                text=[f"{v:.0f}" if pd.notna(v) else "n/a" for v in vals],
                textposition="outside",
                hovertemplate="%{y}: %{x:.1f}<extra></extra>",
            )
        )
        base_layout(fig, 300, "Risk by category", None)
        fig.update_xaxes(range=[0, 105])
        fig.update_yaxes(autorange="reversed")
        st.plotly_chart(fig, width="stretch")
        dis = {k: v for k, v in state.registry.categories.items() if not v.enabled}
        for v in dis.values():
            st.caption(f"{v.name}: disabled. {v.disabled_reason}")

    a, b = st.columns(2)
    with a:
        st.subheader("Top drivers now")
        top = c_now[c_now["status"] == "ok"].sort_values("contribution", ascending=False).head(6)
        st.dataframe(
            pd.DataFrame(
                {
                    "Indicator": top["indicator_id"].map(names),
                    "Risk (0-100)": top["risk"].round(1),
                    "Percentile": (top["percentile"] * 100).round(0),
                    "Points of composite": top["contribution"].round(1),
                }
            ),
            hide_index=True,
            width="stretch",
        )
    with b:
        st.subheader("Largest changes (3 months)")
        ago = c[pd.to_datetime(c["asof"]) <= latest["asof"] - pd.DateOffset(months=3)]
        if len(ago):
            ago = ago[pd.to_datetime(ago["asof"]) == pd.to_datetime(ago["asof"]).max()].set_index("indicator_id")[
                "risk"
            ]
            ch = c_now.set_index("indicator_id")["risk"] - ago
            ch = ch.dropna().sort_values(key=np.abs, ascending=False).head(6)
            st.dataframe(
                pd.DataFrame({"Indicator": ch.index.map(names), "Risk change": ch.round(1).to_numpy()}),
                hide_index=True,
                width="stretch",
            )

    st.subheader("Data freshness and reliability")
    h = state.health
    n_stale = int((h["status"] != "fresh").sum())
    log = state.refresh_log or {}
    st.markdown(
        f"Last refresh: **{fmt_utc(log.get('refreshed_at'))}** via `{log.get('provider', '?')}` · "
        f"{len(h) - n_stale}/{len(h)} source series fresh · "
        f"indicator coverage {latest['weight_coverage']:.0%} · "
        f"vintages: {'yes' if log.get('vintages') else 'no (revised data + assumed release lags)'}"
    )
    if n_stale:
        st.warning("Stale or missing: " + ", ".join(h.loc[h["status"] != "fresh", "series_id"]))


def _recession_card(state: AppState) -> None:
    """Show a probability only if the selected model passed the pre-registered acceptance test."""
    if state.models is None:
        card("Recession probability (6m / 12m)", "Not shown", state.model_note or "No model backtest available yet.")
        return
    metrics = state.models[0]
    if metrics["protocol"].get("synthetic"):
        card("Recession probability (6m / 12m)", "Not shown", "Synthetic demo data: model results are meaningless.")
        return
    hz = metrics["horizons"]
    passed = {h: v["acceptance"]["passed"] for h, v in hz.items()}
    if not any(passed.values()):
        card(
            "Recession probability (6m / 12m)",
            "Not shown",
            "Models failed the pre-registered out-of-sample test (see Historical backtesting). Monitoring-only mode.",
        )
        return
    parts = []
    for h, ok in passed.items():
        live = metrics["live"][h]
        p = live["models"].get(live["selected_model"])
        if ok and p is not None:
            parts.append(f"{h}m: {100 * p:.0f}%")
        else:
            parts.append(f"{h}m: not validated" if not ok else f"{h}m: no complete data for the latest month")
    card(
        "Recession probability (experimental)",
        " · ".join(parts),
        "Selected model passed the pre-registered test; still experimental.",
    )
