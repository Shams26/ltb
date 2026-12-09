"""Display effective settings without exposing credentials or editing runtime state."""

import streamlit as st

from app.config import settings
from app_pages.data import database_ready

st.title("Settings")
st.caption("Effective local configuration. This page is read-only and never displays secrets.")

st.subheader("Safety and account")
st.dataframe(
    [
        {"Setting": "Trading mode", "Value": settings.trading_mode},
        {"Setting": "Live trading enabled", "Value": "Yes" if settings.live_trading_enabled else "No"},
        {"Setting": "Minimum managed equity", "Value": f"${settings.minimum_managed_equity:.2f}"},
        {"Setting": "Paper starting balance", "Value": f"${settings.paper_starting_balance:.2f}"},
        {"Setting": "Maximum concurrent positions", "Value": settings.max_open_positions},
        {"Setting": "Risk per trade cap", "Value": f"{settings.max_risk_per_trade:.2%}"},
        {"Setting": "Minimum setup quality", "Value": f"{settings.min_setup_quality}/100"},
        {"Setting": "A/B minimum net target", "Value": f"${settings.minimum_net_profit_other:.2f}"},
        {"Setting": "C/D minimum net target", "Value": f"${settings.minimum_net_profit_ftf_rftf:.2f}"},
        {"Setting": "Supabase PostgreSQL configured", "Value": "Yes" if database_ready() else "No"},
    ],
    hide_index=True,
)
st.info("Configuration changes must be made in the private local .env file. Restart the app to load them.")
