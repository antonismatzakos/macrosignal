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
            "Licence status as shown on FRED. "
            + (
                "This deployment uses **public-domain series plus the NBER recession dates** (USREC, used with the "
                "citation below) (open-data mode). Other copyrighted series "
                "(Moody's Baa, Chicago Fed NFCI, St. Louis Fed STLFSI4, Cboe VIX) are replaced by public substitutes "
                "described in the methodology; they can be switched on for local use only with "
                "`MACROSIGNAL_RESTRICTED_SOURCES=1`. "
                if state.registry.mode == "open"
                else "**Restricted mode is on:** copyrighted series without public display permission are in use. "
                "Do not publish this deployment. "
            )
            + "The repository and its workflows never publish raw data.\n\n"
            "Recession dates: **National Bureau of Economic Research (NBER), US Business Cycle Expansions and "
            "Contractions** ([nber.org/research/business-cycle-dating](https://www.nber.org/research/business-cycle-dating)), "
            "retrieved as `USREC` from FRED, Federal Reserve Bank of St. Louis."
        )
        rows = [
            {"Series": sid, "Source": c.source, "Licence (FRED badge)": c.licence, "Frequency": c.frequency}
            for sid, c in state.registry.active_raw_series.items()
        ]
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
    with tab2:
        st.markdown((DOCS / "research.md").read_text(encoding="utf-8"))
