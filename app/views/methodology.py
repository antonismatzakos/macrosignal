from __future__ import annotations

from pathlib import Path

import pandas as pd
import streamlit as st
from state import AppState, fmt_utc, models_verdict
from ui import setup_page

import macrosignal

DOCS = Path(__file__).resolve().parents[2] / "docs"


def render(state: AppState) -> None:
    setup_page(state)
    st.title("Methodology")
    log = state.refresh_log or {}
    st.caption(
        f"MacroSignal v{macrosignal.__version__} · scoring: category-weighted percentile baseline; {models_verdict(state.models)} · "
        f"last data refresh {fmt_utc(log.get('refreshed_at'))}"
    )
    tab1, tab3, tab4, tab2 = st.tabs(["Methodology", "Model card", "Data sources", "Research review"])
    with tab1:
        st.markdown((DOCS / "methodology.md").read_text(encoding="utf-8"))
    with tab3:
        st.markdown((DOCS / "model_card.md").read_text(encoding="utf-8"))
    with tab4:
        st.markdown(
            "Data retrieved from **FRED®, Federal Reserve Bank of St. Louis** "
            "([fred.stlouisfed.org](https://fred.stlouisfed.org)), subject to the "
            "[FRED Terms of Use](https://fred.stlouisfed.org/legal/) and to each original owner's terms. "
            "Licence status as shown on FRED. Copyrighted series are displayed here with citation; permission for "
            "public display is still being confirmed with their owners (see the public-release checklist in "
            "docs/operations.md). The repository and its workflows never publish raw data, but tables and charts "
            "here can be exported by viewers, so a public deployment counts as display."
        )
        rows = [
            {"Series": sid, "Source": c.source, "Licence (FRED badge)": c.licence, "Frequency": c.frequency}
            for sid, c in state.registry.raw_series.items()
        ]
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
    with tab2:
        st.markdown((DOCS / "research.md").read_text(encoding="utf-8"))
