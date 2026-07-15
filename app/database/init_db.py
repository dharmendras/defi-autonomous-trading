"""
Database initialization: creates tables and seeds default configuration.

Called once at startup (from main.py and setup.sh). Safe to call multiple
times — CREATE TABLE IF NOT EXISTS is idempotent.
"""

import logging
from datetime import datetime, timezone

from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy import text

from app.config import get_settings
from app.database.models import Base, AgentConfig

logger = logging.getLogger(__name__)
settings = get_settings()


async def init_database() -> None:
    """
    Create all database tables and insert default configuration rows.

    Creates the SQLite database file if it does not exist.
    Inserts default AgentConfig entries on first run (skips if already present).
    Logs the database URL on success.
    """
    engine = create_async_engine(settings.database_url, echo=False)

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    logger.info("Database tables created at: %s", settings.database_url)

    # Seed default config rows
    from sqlalchemy.ext.asyncio import AsyncSession
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy import select

    AsyncSessionFactory = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    default_configs = [
        ("agent_version", "1.0.0"),
        ("network", "sepolia"),
        ("initialized_at", datetime.now(timezone.utc).isoformat()),
        ("circuit_breaker_override", "false"),
    ]

    async with AsyncSessionFactory() as session:
        for key, value in default_configs:
            existing = await session.execute(
                select(AgentConfig).where(AgentConfig.key == key)
            )
            if not existing.scalar_one_or_none():
                session.add(AgentConfig(key=key, value=value))

        await session.commit()

    logger.info(
        "Database initialized successfully — %d default config entries seeded",
        len(default_configs),
    )

    await engine.dispose()
