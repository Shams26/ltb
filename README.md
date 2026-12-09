# CryptoScalp Engine

Staged development of a paper-first cryptocurrency trading system. Live execution is out of scope until the safety and validation phases are complete.

## Architecture

- `app/config.py`: validated environment configuration; paper trading and live trading are separate settings.
- `app/database/`: SQLAlchemy async engine, schema and startup lifecycle.
- `app/exchange/`: exchange interfaces and Kraken integration (market data first; order execution later).
- `app/market/`: normalized market events and candle construction.
- `app/strategies/`, `app/intelligence/`: pure signal generation, regime routing and setup-quality scores.
- `app/risk/`: central risk approval; strategies cannot execute orders directly.
- `app/execution/`: paper execution and position lifecycle; live adapter is gated to a later phase.
- `app/backtesting/`: event-driven historical simulation.
- `app/dashboard/`: Streamlit user interface.

## Database

Phase 1 targets Supabase's hosted PostgreSQL through SQLAlchemy. Set `DATABASE_URL` to the PostgreSQL connection string from Supabase **Connect** (use the pooler URL if direct IPv6 connectivity is unavailable). The publishable key is for Supabase client APIs and is not a PostgreSQL password; it is not used by SQLAlchemy. Never put the database password in source control. Enable row-level security and use a restricted database role for application access. No service-role or exchange secret belongs in the dashboard or browser.

Initial schema: `app_settings`, `exchange_configs`, `trading_pairs`, `market_candles`, `indicator_snapshots`, `market_regimes`, `strategy_signals`, `strategy_performance`, `positions`, `trades`, `orders`, `account_balances`, `daily_performance`, `risk_events`, `system_events`, and `news_blackout_events`. Times are UTC; monetary values use fixed precision numeric fields; signals and orders have stable IDs and timestamps. The schema uses SQLAlchemy metadata in Phase 1; migrations will be introduced before schema changes are deployed.

## Delivery stages

1. Foundation: configuration, structured logging, Supabase/PostgreSQL schema and connection health check, exchange boundary, normalized candle model and safe startup. No orders.
2. Market intelligence: indicators, regime detection, volume analysis and signal routing. ADX <20 alone is not enough to declare a range during a squeeze; a trending route requires ADX >25 plus a confirmed close beyond prior structure.
3. Four isolated strategies and setup-quality scoring.
4. Risk controller, paper fills, positions, exit management and emergency protection.
5. Event-driven backtesting and performance metrics.
6. Streamlit dashboard and controls.
7. Unit/integration and failure-mode validation, all in paper mode.
8. Live readiness review; live execution stays disabled until explicit configuration and manual safeguards pass.

Each stage gets its own implementation and verification before the next starts. Prices and P&L must be cost-aware. A 1% planned risk is not a guarantee of maximum realized loss; the 80% threshold is setup quality, not win probability. Paper shorts remain simulated.

## Local setup (Windows / VS Code)

1. Install Python 3.12+ and Git; open this folder in VS Code.
2. Create and activate a virtual environment: `py -3.12 -m venv .venv`, then `.venv\Scripts\Activate.ps1`.
3. Install dependencies with `python -m pip install -r requirements.txt`.
4. Copy `.env.example` to `.env`, then set `DATABASE_URL` to Supabase's **PostgreSQL connection string**. It starts with `postgresql://` and comes from Project Settings → Database → Connect. `SUPABASE_URL` is the `https://...supabase.co` project API address and cannot be used as `DATABASE_URL`. Do not paste credentials into chat or commit `.env`.
5. Before connecting the app, open Supabase **SQL Editor**, paste [schema.sql](supabase/schema.sql), and run it. The script creates the initial tables, seeds BTC/USD and ETH/USD, enables row-level security, and grants no browser/API table policies. Re-run the script after code updates that add schema columns; its additive `ALTER TABLE ... IF NOT EXISTS` statements are safe to run again.
6. Run the database health check with `.venv\Scripts\python.exe -m app.main`. It performs a read-only `SELECT 1`; it does not create or alter tables.

## Current status

Phase 1 configuration, structured logging, complete initial SQLAlchemy table declarations, the copy-and-run Supabase schema, Kraken REST/WebSocket market-data adapter, normalized candles, and a trade-tick candle builder are implemented. The test suite validates local parsing and aggregation; no live Kraken stream or Supabase database connection has been verified. Run `supabase/schema.sql` in Supabase SQL Editor, then set the replacement PostgreSQL URL locally to run the read-only connection check. No database changes have been made remotely by this project.

Phase 2 now includes RSI, Bollinger Bands, ADX, ATR, volume context, conservative regime classification and auditable signal routing. Tests cover indicator warm-up, volume confirmation, squeeze handling, regime gating, duplicates and conflicts. Run the local checks with `.venv\Scripts\python.exe -B -m pytest -p no:cacheprovider`.

Phase 3 strategy candidates are implemented in `app/strategies/`:

- **A — Mean Reversion:** requires a ranging regime, close outside Bollinger Bands, RSI <30/>70, and a reversal candle. It uses the middle band as the primary target when it lies ahead of price, otherwise a 1.5R target. Signal entry timing is the next candle open.
- **B — SMC/AMD:** requires a tight 5m range, a volume-confirmed liquidity sweep, a later valid FVG/order-block retest, and 1m market-structure confirmation. It records the POI and sweep used.
- **C — Follow-Through:** checks a strong impulse, supported volume, a controlled pullback that preserves the impulse extreme, then a breakout confirmation. Its net target is at least $0.65, scales upward with equity, and it emits no technical stop; the emergency boundary is mandatory.
- **D — Reverse Follow-Through:** checks an impulse, failed continuation, rejection, opposing swing break, volume and confirmation. Its net target is at least $0.65, scales upward with equity, and it emits no technical stop; the emergency boundary is mandatory.

All four produce candidates only. The shared router still decides whether a candidate fits the current regime and conflicts. The score is a **setup-quality score**, not a win probability. A and B are rejected unless modeled net reward after fees, spread and slippage reaches $2. C and D target at least $0.65 net (0.65% of equity above that floor) and require execution-time cost estimates. These are minimum targets when conditions reach the target; they are not guaranteed realized profits. The engine supports paper starting equity from $70 upward, with a $100 default. At the $70 floor, A/B setups need unusually favorable reward relative to the 1% risk budget, so many will be rejected.

Phase 4 adds `RiskController`, fee/slippage-aware sizing, a paper-only execution engine, an exit manager and a Supabase persistence service. The risk controller blocks live mode, stale quotes, wide spreads, low setup quality, duplicate pairs, daily loss/drawdown breaches, aggregate-risk breaches, invalid news calendars when enabled, insufficient depth, wrong stop conventions, and targets that do not meet the minimum net reward. Paper market fills use ask for longs and bid for shorts on entry, then the opposite quote on exit, with slippage and fees. C/D retain no technical stop and must use the emergency loss boundary; that boundary is not a guaranteed maximum realized loss. The database repository persists entry/exit trade and order records; unit tests use a fake repository so they do not create test trades in your Supabase project. The SQL script now adds `minimum_net_profit` fields to trades and positions; re-run it once in Supabase SQL Editor to apply these additive columns.

Phase 5 provides an event-driven backtest runner over synchronized symbol/timeframe candles, realistic modeled spread/fees/slippage, the shared risk gate, next-open versus confirmation-close timing, stop-first ambiguity handling, net trade metrics and chronological walk-forward splits. Signal and router callbacks are explicit inputs; no historical performance is used as a confidence probability.

Phase 6 adds a read-only Streamlit dashboard. Before using it, rerun `supabase/schema.sql` in the Supabase SQL Editor so the additive minimum-profit columns exist. Install dependencies with `.venv\Scripts\python.exe -m pip install -r requirements.txt`, then run `.venv\Scripts\python.exe -m streamlit run streamlit_app.py`. The sidebar opens Overview, Trading, Analytics, Activity, and Settings. It displays persisted trades, signals, positions, and system events from Supabase, plus the managed-capital floor and net-profit targets. It does not place orders or toggle trading mode. The dashboard reads `DATABASE_URL` from Streamlit secrets when deployed, or from the private local `.env` during development. Use the dedicated read-only role template in `supabase/dashboard_reader.sql`, keep dashboard access private, and do not use the main project database password. No credentials are shown in the interface. An empty database produces empty-state messages rather than simulated trading records.

The local Supabase health check verifies `SELECT 1` and all required tables; both passed. The full trading flow is still paper-only. Phase 5's runner is a tested framework; strategy optimization, broad historical datasets, combined out-of-sample reports, and dashboard work remain. No live execution or dashboard is complete. The Kraken WebSocket implementation has local parsing/reconnect coverage but has not been observed running against the live feed. Keep the database URL and exchange credentials only in the ignored local `.env`; never put them in SQL, source code, dashboard output, or chat.
