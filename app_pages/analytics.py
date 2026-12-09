"""Read-only trade and strategy analytics."""

import pandas as pd
import plotly.express as px
import streamlit as st

from app_pages.data import money, read_rows, show_database_unavailable

st.title("Analytics")
st.caption("Metrics use up to 5,000 of the most recent persisted, closed paper trades. They are descriptive and do not imply future results.")

if show_database_unavailable():
    st.stop()

trades = read_rows(
    "SELECT strategy, symbol, net_pnl, actual_fees, opened_at FROM "
    "(SELECT strategy, symbol, net_pnl, actual_fees, opened_at FROM public.trades "
    "WHERE mode='paper' AND state='closed' ORDER BY opened_at DESC LIMIT 5000) recent "
    "ORDER BY opened_at ASC"
)
if trades.empty:
    st.info("Analytics will appear after the paper engine records and closes trades.")
    st.stop()

trades["net_pnl"] = trades["net_pnl"].fillna(0).astype(float)
trades["opened_at"] = pd.to_datetime(trades["opened_at"], utc=True)
trades["cumulative_net_pnl"] = trades["net_pnl"].cumsum()
wins = int((trades["net_pnl"] > 0).sum())
cols = st.columns(4)
cols[0].metric("Closed paper trades", str(len(trades)))
cols[1].metric("Win rate", f"{100 * wins / len(trades):.1f}%")
cols[2].metric("Net P&L", money(trades["net_pnl"].sum()))
cols[3].metric("Average net per trade", money(trades["net_pnl"].mean()))

fig = px.line(trades, x="opened_at", y="cumulative_net_pnl", color="strategy", title="Cumulative realized net P&L")
fig.update_layout(xaxis_title="Trade open time", yaxis_title="Net P&L (USD)", legend_title="Strategy")
st.plotly_chart(fig, width="stretch")
summary = trades.groupby("strategy", as_index=False).agg(
    trades=("net_pnl", "size"), wins=("net_pnl", lambda values: int((values > 0).sum())),
    net_pnl=("net_pnl", "sum"), average_net=("net_pnl", "mean"),
)
summary["win_rate"] = (100 * summary["wins"] / summary["trades"]).round(1)
st.dataframe(summary, hide_index=True)
