from __future__ import annotations

from pathlib import Path

import streamlit as st
from state import AppState
from ui import setup_page

import macrosignal

DOCS = Path(__file__).resolve().parents[2] / "docs"


def render(state: AppState) -> None:
    setup_page(state)
    st.title("Methodology")
    log = state.refresh_log or {}
    st.caption(
        f"MacroSignal v{macrosignal.__version__} · scoring: category-weighted percentile baseline; recession models experimental (failed pre-registered test) · "
        f"last data refresh {log.get('refreshed_at', 'unknown')}"
    )
    tab1, tab3, tab2 = st.tabs(["Methodology", "Model card", "Research review"])
    with tab1:
        st.markdown((DOCS / "methodology.md").read_text(encoding="utf-8"))
    with tab3:
        st.markdown((DOCS / "model_card.md").read_text(encoding="utf-8"))
    with tab2:
        st.markdown((DOCS / "research.md").read_text(encoding="utf-8"))
