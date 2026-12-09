"""Phase 1 application entry point: database health and safe startup only."""

import asyncio

import structlog

from app.database.db_manager import check_database, check_required_schema, create_engine
from app.logging_config import configure_logging


async def main() -> None:
    configure_logging()
    log = structlog.get_logger(__name__)
    engine = create_engine()
    try:
        await check_database(engine)
        await check_required_schema(engine)
        log.info("database_ready", schema_ready=True, trading_mode="paper", order_execution_enabled=False)
    except Exception:
        log.exception("startup_failed")
        raise
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
