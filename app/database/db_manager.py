"""Async SQLAlchemy connection lifecycle and schema initialization."""

from sqlalchemy import bindparam, text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from app.config import settings
from app.database.models import Base


def create_engine() -> AsyncEngine:
    """Create an engine only when database credentials are configured."""
    if not settings.database_configured:
        raise RuntimeError("DATABASE_URL must be a PostgreSQL connection string from Supabase Database > Connect (not SUPABASE_URL).")
    return create_async_engine(settings.database_url.get_secret_value(), pool_pre_ping=True,
                               connect_args={"timeout": 10})


async def check_database(engine: AsyncEngine) -> None:
    """Verify the configured database responds without logging credentials."""
    async with engine.connect() as connection:
        await connection.execute(text("SELECT 1"))


async def check_required_schema(engine: AsyncEngine) -> None:
    """Read-only check that the manually installed Supabase schema is complete."""
    expected = set(Base.metadata.tables)
    query = text(
        "SELECT table_name FROM information_schema.tables "
        "WHERE table_schema = 'public' AND table_name IN :table_names"
    ).bindparams(bindparam("table_names", expanding=True))
    async with engine.connect() as connection:
        result = await connection.execute(query, {"table_names": sorted(expected)})
        found = set(result.scalars())
    missing = expected - found
    if missing:
        raise RuntimeError(f"Supabase schema is incomplete; missing tables: {', '.join(sorted(missing))}")


async def initialize_schema(engine: AsyncEngine) -> None:
    """Create initial development tables; use migrations for deployed changes."""
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
