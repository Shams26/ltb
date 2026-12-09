"""Paper trading positions and trade history."""

import streamlit as st

from app_pages.data import read_rows, show_database_unavailable

st.title("Trading")
st.caption("Read-only paper-trading records. This page cannot create, modify, or close orders.")

if show_database_unavailable():
    st.stop()

positions = read_rows(
    "SELECT id, strategy, symbol, direction, quantity, entry_price, current_price, target_price, "
    "minimum_net_profit, planned_risk, opened_at FROM public.positions WHERE mode='paper' "
    "ORDER BY opened_at DESC LIMIT 250"
)
trades = read_rows(
    "SELECT id, strategy, symbol, direction, entry_price, exit_price, quantity, minimum_net_profit, "
    "gross_pnl, actual_fees, net_pnl, state, exit_reason, opened_at, closed_at "
    "FROM public.trades WHERE mode='paper' ORDER BY opened_at DESC LIMIT 500"
)

st.subheader("Positions")
st.dataframe(positions, hide_index=True) if not positions.empty else st.info("No paper positions recorded.")
st.subheader("Trades")
st.dataframe(trades, hide_index=True) if not trades.empty else st.info("No paper trades recorded.")
