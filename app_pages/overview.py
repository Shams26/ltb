"""System status and account overview."""

import streamlit as st

from app.config import settings
from app_pages.data import money, read_rows, show_database_unavailable

st.title("CryptoScalp Engine")
st.caption("Operations overview · values are from persisted records; no records are fabricated.")

positions = read_rows(
    "SELECT id, strategy, symbol, direction, quantity, entry_price, current_price, opened_at "
    "FROM public.positions WHERE mode = 'paper' ORDER BY opened_at DESC LIMIT 100"
)
trade_summary = read_rows(
    "SELECT COUNT(*) FILTER (WHERE state='closed') AS closed_count, "
    "COALESCE(SUM(net_pnl) FILTER (WHERE state='closed'), 0) AS realized_net_pnl "
    "FROM public.trades WHERE mode='paper'"
)
signals = read_rows(
    "SELECT id, strategy, symbol, direction, setup_quality, status, created_at "
    "FROM public.strategy_signals ORDER BY created_at DESC LIMIT 20"
)

open_count = len(positions)
realized = float(trade_summary.iloc[0]["realized_net_pnl"]) if not trade_summary.empty else 0.0
equity_start = float(settings.paper_starting_balance)
col1, col2, col3, col4 = st.columns(4)
col1.metric("Paper starting capital", money(equity_start), help="Configured paper balance; current exchange/account equity is not yet reconciled.")
col2.metric("Open paper positions", str(open_count))
col3.metric("Recorded realized net P&L", money(realized), help="Sum across all closed paper-trade records.")
col4.metric("Latest signals", str(len(signals)))

with st.container(border=True):
    st.subheader("Operating mode")
    st.write("Paper mode" if settings.trading_mode == "paper" else "Live mode configured")
    st.caption("Dashboard remains read-only. Live trading is blocked in the execution layer during these stages.")

with st.container(border=True):
    st.subheader("Capital and net-profit requirements")
    st.write(f"Minimum managed starting capital: **{money(settings.minimum_managed_equity)}**")
    st.write(f"A/B minimum modeled net reward: **{money(settings.minimum_net_profit_other)}**")
    st.write(f"C/D minimum modeled net target: **{money(settings.minimum_net_profit_ftf_rftf)}**")
    st.caption("These are trade targets screened after modeled costs, not guaranteed profits. Stops, gaps, fees, and slippage can result in losses.")

if show_database_unavailable():
    st.stop()

left, right = st.columns(2)
with left:
    st.subheader("Open paper positions")
    if positions.empty:
        st.info("No paper positions are currently recorded.")
    else:
        st.dataframe(positions, hide_index=True)
with right:
    st.subheader("Recent strategy signals")
    if signals.empty:
        st.info("No strategy signals have been recorded yet.")
    else:
        st.dataframe(signals, hide_index=True)
