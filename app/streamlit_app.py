"""MacroSignal dashboard entry point: `streamlit run app/streamlit_app.py`."""

from __future__ import annotations

import sys
from pathlib import Path

import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent))

st.set_page_config(page_title="MacroSignal", page_icon="📉", layout="wide")

from state import load_state  # noqa: E402
from views import backtesting, data_health, explainability, indicators, methodology, overview  # noqa: E402

state = load_state()

pages = [
    st.Page(
        lambda: overview.render(state),
        title="Overview",
        icon=":material/monitoring:",
        url_path="overview",
        default=True,
    ),
    st.Page(
        lambda: indicators.render(state),
        title="Indicators",
        icon=":material/stacked_line_chart:",
        url_path="indicators",
    ),
    st.Page(
        lambda: backtesting.render(state),
        title="Historical backtesting",
        icon=":material/history:",
        url_path="backtesting",
    ),
    st.Page(
        lambda: explainability.render(state),
        title="Explainability",
        icon=":material/account_tree:",
        url_path="explainability",
    ),
    st.Page(
        lambda: methodology.render(state), title="Methodology", icon=":material/menu_book:", url_path="methodology"
    ),
    st.Page(
        lambda: data_health.render(state),
        title="Data health",
        icon=":material/health_and_safety:",
        url_path="data-health",
    ),
]

with st.sidebar:
    st.markdown("### MacroSignal")
    st.caption("Financial crisis early warning: United States")
    if st.button("Reload data", help="Clear cache and reload stored data / refresh if stale"):
        st.cache_resource.clear()
        st.rerun()
    st.caption(
        "Research and monitoring tool. Not investment advice. Scores are relative risk indicators, "
        "not probabilities. Crises cannot be predicted with certainty."
    )
    st.caption(
        "Data: FRED®, Federal Reserve Bank of St. Louis, and the original owners listed under "
        "Methodology → Data sources. Some series are copyrighted and used with citation."
    )
    st.caption(
        "This product uses the FRED® API but is not endorsed or certified by the Federal Reserve Bank of "
        "St. Louis. By using this app you are bound by the "
        "[FRED® API Terms of Use](https://fred.stlouisfed.org/docs/api/terms_of_use.html)."
    )

st.navigation(pages).run()
