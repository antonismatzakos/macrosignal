from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from state import AppState
from ui import INK_2, SERIES, add_recessions, base_layout, recession_caption, setup_page


def _latest_features(state: AppState) -> pd.DataFrame:
    f = state.features
    return f[pd.to_datetime(f["asof"]) == pd.to_datetime(f["asof"]).max()].set_index("indicator_id")


def render(state: AppState) -> None:
    setup_page(state)
    st.title("Indicators")
    reg = state.registry
    f = _latest_features(state)
    c = state.contributions
    c = c[pd.to_datetime(c["asof"]) == pd.to_datetime(c["asof"]).max()].set_index("indicator_id")

    rows = []
    for iid, ind in reg.mode_indicators.items():
        r = f.loc[iid] if iid in f.index else pd.Series(dtype=object)
        rows.append(
            {
                "Indicator": ind.name,
                "Category": reg.categories[ind.category].name,
                "Latest": r.get("level"),
                "Signal": r.get("signal"),
                "Month": pd.to_datetime(r.get("observation_month")).strftime("%Y-%m")
                if pd.notna(r.get("observation_month"))
                else "",
                "Available": pd.to_datetime(r.get("last_available")).strftime("%Y-%m-%d")
                if pd.notna(r.get("last_available"))
                else "",
                "Percentile": round(100 * r.get("percentile"), 0) if pd.notna(r.get("percentile")) else None,
                "Risk": round(c.loc[iid, "risk"], 1) if iid in c.index and pd.notna(c.loc[iid, "risk"]) else None,
                "Status": c.loc[iid, "status"] if iid in c.index else "n/a",
                "Contribution": round(c.loc[iid, "contribution"], 1) if iid in c.index else None,
            }
        )
    st.dataframe(
        pd.DataFrame(rows),
        hide_index=True,
        width="stretch",
        column_config={
            "Latest": st.column_config.NumberColumn(format="%.2f"),
            "Signal": st.column_config.NumberColumn(format="%.2f"),
            "Risk": st.column_config.ProgressColumn(min_value=0, max_value=100, format="%.0f"),
        },
    )

    st.divider()
    iid = st.selectbox("Indicator", list(reg.mode_indicators), format_func=lambda k: reg.indicators[k].name)
    ind = reg.indicators[iid]
    hist = state.history[iid].dropna(how="all")
    r = f.loc[iid] if iid in f.index else pd.Series(dtype=object)

    m1, m2, m3, m4, m5 = st.columns(5)
    m1.metric("Latest value", f"{r.get('level', float('nan')):,.2f}", help=ind.unit)
    m2.metric("Change 3m", f"{r.get('change_3m', float('nan')):+,.2f}")
    m3.metric("Change 12m", f"{r.get('change_12m', float('nan')):+,.2f}")
    m4.metric("Historical percentile", f"{100 * r.get('percentile', float('nan')):.0f}")
    m5.metric("Risk (0-100)", f"{c.loc[iid, 'risk']:.0f}" if iid in c.index and pd.notna(c.loc[iid, "risk"]) else "n/a")

    if hist.empty:
        st.info("No data.")
        return
    lo, hi = hist.index.min().to_pydatetime(), hist.index.max().to_pydatetime()
    default_lo = max(lo, (hist.index.max() - pd.DateOffset(years=30)).to_pydatetime())
    start, end = st.slider("Date range", min_value=lo, max_value=hi, value=(default_lo, hi), format="YYYY-MM")
    view = hist.loc[start:end]

    show_signal = ind.signal != "level"
    fig = go.Figure()
    y = view["signal"] if show_signal else view["value"]
    fig.add_scatter(x=view.index, y=y, name=ind.name, line=dict(color=SERIES[0], width=2))
    if ind.threshold:
        th = ind.threshold
        fig.add_hline(
            y=th.value,
            line=dict(color=INK_2, dash="dash", width=1),
            annotation_text=f"{th.label} ({'source-supported' if th.basis == 'source_supported' else 'experimental'})",
            annotation_font_color=INK_2,
        )
    add_recessions(fig, state, pd.Timestamp(start))
    fig.update_xaxes(range=[start, end])
    base_layout(fig, 420, f"{ind.name} ({'signal: ' + ind.signal if show_signal else ind.unit})")
    fig.update_layout(showlegend=False)
    st.plotly_chart(fig, width="stretch")
    recession_caption()

    st.markdown(f"**Interpretation.** {ind.interpretation}")
    st.markdown(
        f"**Risk direction.** {'Higher' if ind.direction == 1 else 'Lower'} values of the signal mean more risk. "
        "Risk = 100 × max(0, 2q − 1), where q is the direction-adjusted percentile of the latest signal within its own "
        "history known at that date."
    )
    if r.get("threshold_breached") is not None and ind.threshold:
        st.markdown(
            f"**Threshold.** {ind.threshold.label}: {'**breached**' if r['threshold_breached'] else 'not breached'}; "
            f"current run {int(r.get('breach_run_months') or 0)} months; {int(r.get('breach_months_24m') or 0)} of the last 24 months"
            + ("; re-normalising after a breach." if r.get("renormalising") else ".")
        )
    st.markdown("**Official sources**")
    for s_ in ind.inputs:
        rs = reg.raw_series[s_]
        st.markdown(
            f"- `{s_}`: {rs.source}. Licence: {rs.licence}. Frequency {rs.frequency}; assumed release lag {rs.lag_days} days "
            f"after period {'start' if rs.lag_reference == 'period_start' else 'end'}."
            + (" **Whole history re-estimated each release (revised_history).**" if rs.revised_history else "")
            + f" [FRED](https://fred.stlouisfed.org/series/{s_})"
        )
