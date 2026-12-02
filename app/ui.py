"""Shared styling, banners and Plotly helpers (dark theme)."""

from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from state import AppState, recession_periods

# Dark-mode palette (validated reference palette, dark steps)
SURFACE = "#191919"
PAGE = "#0b0b0b"
INK = "#efefef"
INK_2 = "#9c9c9c"
GRID = "#303030"
AXIS = "#474747"
SERIES = ["#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23", "#9887ef", "#eb6263"]
RECESSION_FILL = "rgba(156,156,156,0.16)"

BAND_STYLE = {  # colour + icon; colour never carries meaning alone
    "Low": ("#0aac23", "●"),
    "Moderate": ("#84b9f3", "◐"),
    "Elevated": ("#fbb315", "▲"),
    "High": ("#f18a59", "▲▲"),
    "Severe": ("#dc3c3d", "■"),
}

CATEGORY_COLOR = {
    "monetary": SERIES[0],
    "credit": SERIES[1],
    "labour": SERIES[2],
    "real": SERIES[3],
    "market": SERIES[4],
    "structural": SERIES[6],
}

CSS = f"""
<style>
.block-container {{padding-top: 1.6rem; max-width: 1400px;}}
.ms-card {{background:{SURFACE}; border:1px solid rgba(255,255,255,0.10); border-radius:10px; padding:14px 16px; height:100%;}}
.ms-label {{color:{INK_2}; font-size:0.78rem; text-transform:uppercase; letter-spacing:0.06em;}}
.ms-value {{color:{INK}; font-size:2.1rem; font-weight:600; line-height:1.2; font-variant-numeric: tabular-nums;}}
.ms-sub {{color:{INK_2}; font-size:0.85rem;}}
.ms-banner {{border-radius:8px; padding:10px 14px; margin-bottom:12px; font-size:0.92rem;}}
.ms-synth {{background:#3a2a05; border:1px solid #d28e05; color:#ffe3a3;}}
.ms-warn {{background:#3a1a12; border:1px solid #f18a59; color:#ffd2bd;}}
.ms-info {{background:#0e2440; border:1px solid #338ced; color:#cce3fd;}}
</style>
"""


def setup_page(state: AppState) -> None:
    st.markdown(CSS, unsafe_allow_html=True)
    if state.synthetic:
        st.markdown(
            "<div class='ms-banner ms-synth'><b>SYNTHETIC DEMO DATA.</b> Every number on this page is generated "
            "for demonstration and is <b>not</b> a real economic observation. Configure a FRED API key to load "
            f"real data. {state.mode_note}</div>",
            unsafe_allow_html=True,
        )
    if state.registry.include_restricted:
        st.markdown(
            "<div class='ms-banner ms-warn'><b>RESTRICTED DATA MODE.</b> Copyrighted series (Moody's Baa, NFCI, "
            "STLFSI4, VIX) are in use without public display permission. For private, local research only: do not "
            "publish this deployment. Unset MACROSIGNAL_RESTRICTED_SOURCES to use public-domain data only.</div>",
            unsafe_allow_html=True,
        )


def banner(text: str, kind: str = "info") -> None:
    st.markdown(f"<div class='ms-banner ms-{kind}'>{text}</div>", unsafe_allow_html=True)


def card(label: str, value: str, sub: str = "") -> None:
    st.markdown(
        f"<div class='ms-card'><div class='ms-label'>{label}</div><div class='ms-value'>{value}</div>"
        f"<div class='ms-sub'>{sub}</div></div>",
        unsafe_allow_html=True,
    )


def band_badge(band: str | None) -> str:
    if not band:
        return "n/a"
    color, icon = BAND_STYLE[band]
    return f"<span style='color:{color}'>{icon}</span> {band}"


def base_layout(fig: go.Figure, height: int = 360, title: str | None = None, yrange: list | None = None) -> go.Figure:
    fig.update_layout(
        template="plotly_dark",
        paper_bgcolor=SURFACE,
        plot_bgcolor=SURFACE,
        font=dict(color=INK, size=12),
        height=height,
        margin=dict(l=48, r=16, t=40 if title else 16, b=36),
        title=dict(text=title, font=dict(size=14, color=INK)) if title else None,
        hovermode="x unified",
        legend=dict(orientation="h", y=1.08, x=0, font=dict(color=INK_2)),
    )
    fig.update_xaxes(
        gridcolor=GRID, linecolor=AXIS, tickfont=dict(color=INK_2), showspikes=True, spikecolor=AXIS, spikethickness=1
    )
    fig.update_yaxes(gridcolor=GRID, linecolor=AXIS, tickfont=dict(color=INK_2), zeroline=False)
    if yrange:
        fig.update_yaxes(range=yrange)
    return fig


def add_recessions(fig: go.Figure, state: AppState, start: pd.Timestamp | None = None) -> go.Figure:
    for a, b in recession_periods(state):
        if start is not None and b < start:
            continue
        a = max(a, start) if start is not None else a
        fig.add_vrect(x0=a, x1=b, fillcolor=RECESSION_FILL, line_width=0, layer="below")
    return fig


def recession_caption() -> None:
    st.caption(
        "Grey shading: NBER recessions (source: NBER business cycle dating, via FRED USREC). Recession dates are announced 4-21 months after the fact."
    )
