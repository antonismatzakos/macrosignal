from __future__ import annotations

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from state import AppState, recession_periods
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
    banner(
        "<b>Phase 3 not yet implemented.</b> No predictive model has been trained or validated, so no probabilities are "
        "shown. This page gives a <b>descriptive</b> check of the composite score: it is computed point-in-time "
        "(only data available at each date, assumed release lags) but uses <b>latest revised data</b> where vintages "
        "were not loaded, and NFCI/STLFSI4 histories are re-estimated by their publishers. Treat it as optimistic.",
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
                    if pd.Timestamp(d) >= comp.index.min()
                    else np.nan
                    for _, d in NON_RECESSION_EPISODES
                ],
            }
        ),
        hide_index=True,
        width="stretch",
    )
    st.caption(
        "These are equity-market or financial-stress events, not NBER recessions. A high systemic stress score here is "
        "the intended behaviour; it must not be read as a recession call."
    )
