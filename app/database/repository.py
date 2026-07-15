"""
Async database repository for agent decision records.

All database operations are async (aiosqlite) to avoid blocking the FastAPI
event loop. The repository is the single point of access for all DB reads
and writes — no raw SQL outside this class.

Thread safety note: SQLite is not safe for concurrent writes from multiple
threads. All writes go through this async repo which serializes them
through the asyncio event loop. Never share raw DB connections across threads.
"""

import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import sessionmaker

from app.config import get_settings
from app.database.models import AgentConfig, Base, Decision
from app.state.agent_state import AgentState

logger = logging.getLogger(__name__)
settings = get_settings()

_engine = create_async_engine(settings.database_url, echo=False)
_AsyncSessionFactory = sessionmaker(
    _engine, class_=AsyncSession, expire_on_commit=False
)


class DecisionRepository:
    """Async CRUD operations for agent decisions and configuration."""

    async def save_decision(self, state: AgentState, latency_ms: float) -> int:
        """
        Persist a completed agent cycle's state to the decisions table.

        Args:
            state: Fully populated AgentState from a completed cycle.
            latency_ms: Total cycle duration in milliseconds.

        Returns:
            Database ID of the newly inserted decision row.
        """
        async with _AsyncSessionFactory() as session:
            decision = Decision(
                cycle_id=state["cycle_id"],
                cycle_number=state["cycle_number"],
                timestamp=datetime.fromisoformat(state["timestamp"].replace("Z", "+00:00"))
                    if isinstance(state["timestamp"], str) else state["timestamp"],
                eth_price_usd=state.get("eth_price_usd", 0.0),
                eth_price_change_1h=state.get("eth_price_change_1h", 0.0),
                pool_liquidity_usd=state.get("pool_liquidity_usd", 0.0),
                volume_24h_usd=state.get("volume_24h_usd", 0.0),
                fear_greed_index=state.get("fear_greed_index", 50),
                sentiment_label=state.get("sentiment_label", "neutral"),
                risk_score=state.get("risk_score", 0.0),
                risk_flags=json.dumps(state.get("risk_flags", [])),
                circuit_breaker_active=state.get("circuit_breaker_active", False),
                position_size_eth=state.get("position_size_eth", 0.0),
                decision=state.get("decision", "HOLD"),
                confidence=state.get("decision_confidence", 0.0),
                reasoning=state.get("decision_reasoning", ""),
                summary=state.get("decision_summary", ""),
                trade_executed=state.get("trade_executed", False),
                tx_hash=state.get("tx_hash") or None,
                tx_status=state.get("tx_status", "skipped"),
                gas_used=state.get("gas_used") or None,
                gas_price_gwei=state.get("gas_price_gwei") or None,
                execution_reason=state.get("execution_reason", ""),
                errors=json.dumps(state.get("errors", [])),
                cycle_latency_ms=latency_ms,
                status=state.get("status", "completed"),
            )
            session.add(decision)
            await session.commit()
            await session.refresh(decision)
            logger.debug("Saved decision id=%d cycle_id=%s", decision.id, decision.cycle_id)
            return decision.id

    async def get_decision(self, decision_id: int) -> Optional[dict]:
        """
        Fetch a single decision by its primary key.

        Args:
            decision_id: Integer primary key from the decisions table.

        Returns:
            Decision as a dict, or None if not found.
        """
        async with _AsyncSessionFactory() as session:
            result = await session.execute(
                select(Decision).where(Decision.id == decision_id)
            )
            row = result.scalar_one_or_none()
            return self._row_to_dict(row) if row else None

    async def get_recent_decisions(self, limit: int = 20) -> list:
        """
        Return the most recent N decisions in reverse chronological order.

        Args:
            limit: Maximum number of records to return.

        Returns:
            List of decision dicts.
        """
        async with _AsyncSessionFactory() as session:
            result = await session.execute(
                select(Decision)
                .order_by(Decision.timestamp.desc())
                .limit(limit)
            )
            rows = result.scalars().all()
            return [self._row_to_dict(r) for r in rows]

    async def get_decisions_by_type(self, decision_type: str, limit: int = 10) -> list:
        """
        Return recent decisions filtered by decision type (BUY/SELL/HOLD).

        Args:
            decision_type: One of "BUY", "SELL", or "HOLD".
            limit: Maximum records to return.

        Returns:
            List of matching decision dicts.
        """
        async with _AsyncSessionFactory() as session:
            result = await session.execute(
                select(Decision)
                .where(Decision.decision == decision_type.upper())
                .order_by(Decision.timestamp.desc())
                .limit(limit)
            )
            rows = result.scalars().all()
            return [self._row_to_dict(r) for r in rows]

    async def count_recent_losses(self, window_minutes: int) -> int:
        """
        Count failed trade attempts within a sliding time window.

        Used by the circuit breaker to determine if trading should halt.
        A "loss" is any cycle where trade_executed=True and tx_status="failed".

        Args:
            window_minutes: How far back to look (e.g. 60 for last hour).

        Returns:
            Count of loss records in the window.
        """
        cutoff = datetime.now(timezone.utc) - timedelta(minutes=window_minutes)
        async with _AsyncSessionFactory() as session:
            result = await session.execute(
                select(func.count(Decision.id)).where(
                    Decision.trade_executed == True,
                    Decision.tx_status == "failed",
                    Decision.timestamp >= cutoff,
                )
            )
            count = result.scalar_one()
            return count or 0

    async def get_stats(self) -> dict:
        """
        Return aggregate statistics across all recorded decisions.

        Returns:
            Dict with: total_cycles, buy_count, sell_count, hold_count,
            trade_success_count, trade_fail_count, trade_skip_count,
            win_rate_pct.
        """
        async with _AsyncSessionFactory() as session:
            total = (await session.execute(select(func.count(Decision.id)))).scalar_one() or 0

            buy_count = (
                await session.execute(
                    select(func.count(Decision.id)).where(Decision.decision == "BUY")
                )
            ).scalar_one() or 0

            sell_count = (
                await session.execute(
                    select(func.count(Decision.id)).where(Decision.decision == "SELL")
                )
            ).scalar_one() or 0

            hold_count = (
                await session.execute(
                    select(func.count(Decision.id)).where(Decision.decision == "HOLD")
                )
            ).scalar_one() or 0

            success_count = (
                await session.execute(
                    select(func.count(Decision.id)).where(
                        Decision.trade_executed == True,
                        Decision.tx_status == "success",
                    )
                )
            ).scalar_one() or 0

            fail_count = (
                await session.execute(
                    select(func.count(Decision.id)).where(
                        Decision.trade_executed == True,
                        Decision.tx_status == "failed",
                    )
                )
            ).scalar_one() or 0

            skip_count = (
                await session.execute(
                    select(func.count(Decision.id)).where(Decision.tx_status == "skipped")
                )
            ).scalar_one() or 0

            total_trades = success_count + fail_count
            win_rate = round(success_count / total_trades * 100, 1) if total_trades > 0 else 0.0

            return {
                "total_cycles": total,
                "buy_count": buy_count,
                "sell_count": sell_count,
                "hold_count": hold_count,
                "trade_success_count": success_count,
                "trade_fail_count": fail_count,
                "trade_skip_count": skip_count,
                "win_rate_pct": win_rate,
            }

    async def get_latest_decision(self) -> Optional[dict]:
        """
        Return the single most recent decision record.

        Returns:
            Most recent decision as a dict, or None if database is empty.
        """
        async with _AsyncSessionFactory() as session:
            result = await session.execute(
                select(Decision).order_by(Decision.timestamp.desc()).limit(1)
            )
            row = result.scalar_one_or_none()
            return self._row_to_dict(row) if row else None

    @staticmethod
    def _row_to_dict(row: Decision) -> dict:
        """
        Convert a Decision ORM row to a JSON-serializable dictionary.

        Args:
            row: SQLAlchemy Decision model instance.

        Returns:
            Dict representation with JSON fields deserialized.
        """
        return {
            "id": row.id,
            "cycle_id": row.cycle_id,
            "cycle_number": row.cycle_number,
            "timestamp": row.timestamp.isoformat() if row.timestamp else None,
            "eth_price_usd": row.eth_price_usd,
            "eth_price_change_1h": row.eth_price_change_1h,
            "pool_liquidity_usd": row.pool_liquidity_usd,
            "volume_24h_usd": row.volume_24h_usd,
            "fear_greed_index": row.fear_greed_index,
            "sentiment_label": row.sentiment_label,
            "risk_score": row.risk_score,
            "risk_flags": json.loads(row.risk_flags) if row.risk_flags else [],
            "circuit_breaker_active": row.circuit_breaker_active,
            "position_size_eth": row.position_size_eth,
            "decision": row.decision,
            "confidence": row.confidence,
            "reasoning": row.reasoning,
            "summary": row.summary,
            "trade_executed": row.trade_executed,
            "tx_hash": row.tx_hash,
            "tx_status": row.tx_status,
            "gas_used": row.gas_used,
            "gas_price_gwei": row.gas_price_gwei,
            "execution_reason": row.execution_reason,
            "errors": json.loads(row.errors) if row.errors else [],
            "cycle_latency_ms": row.cycle_latency_ms,
            "status": row.status,
        }
