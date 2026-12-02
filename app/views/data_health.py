from __future__ import annotations

import pandas as pd
import streamlit as st
from state import AppState
from ui import setup_page


def _utc(x) -> pd.Timestamp:
    t = pd.Timestamp(x)
    return t.tz_localize("UTC") if t.tzinfo is None else t.tz_convert("UTC")


def render(state: AppState) -> None:
    setup_page(state)
    st.title("Data health")
    log = state.refresh_log or {}
    h = state.health
    a, b, c, d = st.columns(4)
    a.metric("Provider", log.get("provider", "unknown"))
    ra = log.get("refreshed_at")
    b.metric("Last refresh", _utc(ra).strftime("%d %b %Y %H:%M UTC") if ra else "never", help=str(ra or ""))
    c.metric("Fresh series", f"{int((h['status'] == 'fresh').sum())} / {len(h)}")
    failed = [s for s in log.get("series", []) if s["status"] != "ok"]
    d.metric("Fetch / validation failures", len(failed))

    st.subheader("Source series")
    st.dataframe(h, hide_index=True, width="stretch")
    st.caption(
        "Staleness = days since the latest observation became available (assumed release lag or ALFRED date), "
        "compared with the per-frequency limit in config/settings.yaml. Missing values are kept as gaps; nothing is "
        "back-filled or interpolated."
    )

    st.subheader("Last refresh per series")
    if log.get("series"):
        st.dataframe(pd.DataFrame(log["series"]), hide_index=True, width="stretch")
    st.subheader("Validation")
    v = state.validation or {}
    if v.get("series"):
        vt = pd.DataFrame(v["series"])
        vt["failures"] = vt["failures"].map(lambda x: "; ".join(x))
        vt["warnings"] = vt["warnings"].map(lambda x: "; ".join(x))
        st.dataframe(vt, hide_index=True, width="stretch")
        st.caption(f"Checked at {v.get('checked_at')}")
