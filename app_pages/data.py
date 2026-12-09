"""Bounded read-only queries used by the Streamlit dashboard."""

import asyncio
from typing import Any

import pandas as pd
import streamlit as st
from streamlit.errors import StreamlitSecretNotFoundError
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.config import settings


def safe_database_error(error: Exception) -> str:
    """Describe common database failures without exposing a connection string."""
    original = getattr(error, "orig", error)
    sqlstate = getattr(original, "sqlstate", None) or getattr(original, "pgcode", None)
    if sqlstate in {"28P01", "28000"}:
        return "Supabase rejected the database username or password. Check the local .env or hosted DATABASE_URL secret."
    if sqlstate in {"42P01", "42703"}:
        return "The database schema is missing a table or column. Rerun supabase/schema.sql in the Supabase SQL Editor."
    if sqlstate == "42501":
        return "The database role lacks read access. Apply the dashboard reader grants and SELECT policies."
    if isinstance(original, (TimeoutError, OSError)):
        return "Could not reach Supabase. Check the pooler host and port, network access, and SSL settings."
    return "The Supabase query failed. Check the database URL, schema, and read permissions. The connection details are hidden."


def dashboard_database_url() -> str | None:
    """Resolve the server-side Streamlit secret, falling back to local .env."""
    if settings.database_configured:
        return settings.database_url.get_secret_value()
    try:
        raw_url = st.secrets.get("DATABASE_URL")
    except StreamlitSecretNotFoundError:
        raw_url = None
    if not isinstance(raw_url, str) or not raw_url.strip():
        return None
    raw_url = raw_url.strip()
    if raw_url.startswith("postgresql://"):
        return raw_url.replace("postgresql://", "postgresql+asyncpg://", 1)
    if raw_url.startswith("postgres://"):
        return raw_url.replace("postgres://", "postgresql+asyncpg://", 1)
    if raw_url.startswith("postgresql+asyncpg://"):
        return raw_url
    return None


def database_ready() -> bool:
    return dashboard_database_url() is not None


@st.cache_data(ttl=15, show_spinner=False)
def read_rows(query: str) -> pd.DataFrame:
    """Run a fixed, page-authored SELECT and return at most its specified rows."""
    database_url = dashboard_database_url()
    if database_url is None:
        return pd.DataFrame()

    async def fetch() -> list[dict[str, Any]]:
        engine = create_async_engine(
            database_url,
            pool_pre_ping=True,
            connect_args={"timeout": 8},
        )
        try:
            async with engine.connect() as connection:
                result = await connection.execute(text(query))
                return [dict(row) for row in result.mappings().all()]
        finally:
            await engine.dispose()

    try:
        return pd.DataFrame(asyncio.run(fetch()))
    except Exception as error:
        st.error(safe_database_error(error))
        return pd.DataFrame()


def show_database_unavailable() -> bool:
    if database_ready():
        return False
    st.info("Set DATABASE_URL in your deploy platform's Secrets (or in local .env), then restart the app to load Supabase data.")
    return True


def money(value: Any) -> str:
    try:
        return f"${float(value):,.2f}"
    except (TypeError, ValueError):
        return "$0.00"
