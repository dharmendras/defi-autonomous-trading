"""
SQLAlchemy ORM models for the agent decision log database.

Two tables:
- decisions: one row per agent cycle, storing all state fields
- agent_config: key-value store for runtime configuration

Using SQLite for the POC. To migrate to PostgreSQL, only DATABASE_URL
in .env needs to change — SQLAlchemy handles the rest.
"""

from datetime import datetime

from sqlalchemy import Boolean, Column, DateTime, Float, Integer, String, Text
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """Base class for all SQLAlchemy ORM models."""


class Decision(Base):
    """Stores the complete outcome of one agent decision cycle."""

    __tablename__ = "decisions"

    id = Column(Integer, primary_key=True, autoincrement=True)
    cycle_id = Column(String(36), unique=True, nullable=False, index=True)
    cycle_number = Column(Integer, nullable=False)
    timestamp = Column(DateTime, nullable=False, default=datetime.utcnow)

    # Market signals
    eth_price_usd = Column(Float, nullable=False, default=0.0)
    eth_price_change_1h = Column(Float, nullable=False, default=0.0)
    pool_liquidity_usd = Column(Float, nullable=False, default=0.0)
    volume_24h_usd = Column(Float, nullable=False, default=0.0)
    fear_greed_index = Column(Integer, nullable=False, default=50)
    sentiment_label = Column(String(20), nullable=False, default="neutral")

    # Risk evaluation
    risk_score = Column(Float, nullable=False, default=0.0)
    risk_flags = Column(Text, nullable=False, default="[]")     # JSON array
    circuit_breaker_active = Column(Boolean, nullable=False, default=False)
    position_size_eth = Column(Float, nullable=False, default=0.0)

    # Decision
    decision = Column(String(10), nullable=False, default="HOLD")
    confidence = Column(Float, nullable=False, default=0.0)
    reasoning = Column(Text, nullable=False, default="")
    summary = Column(Text, nullable=False, default="")

    # Execution
    trade_executed = Column(Boolean, nullable=False, default=False)
    tx_hash = Column(String(66), nullable=True)
    tx_status = Column(String(20), nullable=False, default="skipped")
    gas_used = Column(Integer, nullable=True)
    gas_price_gwei = Column(Float, nullable=True)
    execution_reason = Column(Text, nullable=False, default="")

    # Metadata
    errors = Column(Text, nullable=False, default="[]")         # JSON array
    cycle_latency_ms = Column(Float, nullable=False, default=0.0)
    status = Column(String(20), nullable=False, default="completed")


class AgentConfig(Base):
    """Key-value store for runtime agent configuration."""

    __tablename__ = "agent_config"

    id = Column(Integer, primary_key=True, autoincrement=True)
    key = Column(String(100), unique=True, nullable=False, index=True)
    value = Column(Text, nullable=False)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)
