"""Bounded read-only queries used by the Streamlit dashboard."""

import asyncio
import pandas as pd
import streamlit as st
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.config import settings


def database_ready() -> bool:
    return settings.database_configured


@st.cache_data(ttl=15, show_spinner=False)
def read_rows(query: str) -> pd.DataFrame:
    """Run a fixed, page-authored SELECT and return at most its specified rows."""
    if not database_ready():
        return pd.DataFrame()

    async def fetch() -> list[dict[str, Any]]:
        engine = create_async_engine(
            settings.database_url.get_secret_value(),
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
    except Exception:
        st.error("Could not load Supabase data. Check the local database URL, network access, and that the latest schema is installed.")
        return pd.DataFrame()


def show_database_unavailable() -> bool:
    if database_ready():
        return False
    st.info("Set DATABASE_URL in the local .env file, then restart Streamlit to load Supabase data.")
    return True


def money(value: Any) -> str:
    try:
        return f"${float(value):,.2f}"
    except (TypeError, ValueError):
        return "$0.00"
