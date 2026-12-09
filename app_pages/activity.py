"""Recent operational events and risk decisions."""

import streamlit as st

from app_pages.data import read_rows, show_database_unavailable

st.title("Activity")
st.caption("Recent persisted system events and risk decisions.")

if show_database_unavailable():
    st.stop()

events = read_rows(
    "SELECT created_at, category, severity, message, details FROM public.system_events "
    "ORDER BY created_at DESC LIMIT 200"
)
risk = read_rows(
    "SELECT created_at, event_type, accepted, reason, details FROM public.risk_events "
    "ORDER BY created_at DESC LIMIT 200"
)
st.subheader("System events")
st.dataframe(events, hide_index=True) if not events.empty else st.info("No system events recorded.")
st.subheader("Risk decisions")
st.dataframe(risk, hide_index=True) if not risk.empty else st.info("No risk decisions recorded.")
