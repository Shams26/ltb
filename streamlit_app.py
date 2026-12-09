"""Read-only operations dashboard for CryptoScalp Engine."""

import streamlit as st

st.set_page_config(
    page_title="CryptoScalp Engine",
    page_icon=":material/candlestick_chart:",
    layout="wide",
)

page = st.navigation(
    [
        st.Page("app_pages/overview.py", title="Overview", icon=":material/dashboard:"),
        st.Page("app_pages/trading.py", title="Trading", icon=":material/candlestick_chart:"),
        st.Page("app_pages/analytics.py", title="Analytics", icon=":material/monitoring:"),
        st.Page("app_pages/activity.py", title="Activity", icon=":material/list_alt:"),
        st.Page("app_pages/settings.py", title="Settings", icon=":material/settings:"),
    ],
    position="sidebar",
)

with st.sidebar:
    st.caption("Paper-first · read-only dashboard")
    st.warning("Live order execution is disabled in this development phase.", icon=":material/lock:")

page.run()
