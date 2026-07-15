"""
Agent cycle trace API routes.

GET  /traces/{cycle_id}  — full agent state trace for a specific cycle
GET  /traces/latest      — complete trace for the most recent cycle
"""

import logging

from fastapi import APIRouter, HTTPException

from app.api.schemas import TraceResponse
from app.database.repository import DecisionRepository

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/traces", tags=["traces"])


@router.get("/latest", response_model=TraceResponse)
async def get_latest_trace() -> TraceResponse:
    """
    Return the full state trace for the most recent agent cycle.

    The trace includes every field from AgentState — market data, risk
    evaluation, LLM reasoning, and execution result. This is the audit trail.

    Returns 404 if no cycles have been recorded yet.
    """
    repo = DecisionRepository()
    latest = await repo.get_latest_decision()
    if not latest:
        raise HTTPException(status_code=404, detail="No cycles recorded yet")

    return _decision_to_trace(latest)


@router.get("/{cycle_id}", response_model=TraceResponse)
async def get_trace(cycle_id: str) -> TraceResponse:
    """
    Return the full state trace for a specific agent cycle.

    Args:
        cycle_id: UUID string identifying the cycle (from cycle_id field).

    Returns 404 if the cycle_id does not exist.
    """
    repo = DecisionRepository()
    decisions = await repo.get_recent_decisions(limit=1000)
    match = next((d for d in decisions if d["cycle_id"] == cycle_id), None)

    if not match:
        raise HTTPException(
            status_code=404,
            detail=f"Cycle {cycle_id} not found",
        )

    return _decision_to_trace(match)


def _decision_to_trace(decision: dict) -> TraceResponse:
    """
    Convert a decision dict from the repository to a TraceResponse.

    Args:
        decision: Raw decision dict from DecisionRepository.

    Returns:
        Fully populated TraceResponse.
    """
    return TraceResponse(
        cycle_id=decision["cycle_id"],
        cycle_number=decision["cycle_number"],
        timestamp=decision["timestamp"] or "",
        eth_price_usd=decision["eth_price_usd"],
        eth_price_change_1h=decision["eth_price_change_1h"],
        pool_liquidity_usd=decision["pool_liquidity_usd"],
        volume_24h_usd=decision["volume_24h_usd"],
        fear_greed_index=decision["fear_greed_index"],
        sentiment_label=decision["sentiment_label"],
        news_headlines=[],  # Not stored in DB — reassembled from sentiment
        risk_score=decision["risk_score"],
        risk_flags=decision["risk_flags"],
        circuit_breaker_active=decision["circuit_breaker_active"],
        position_size_eth=decision["position_size_eth"],
        decision=decision["decision"],
        decision_confidence=decision["confidence"],
        decision_reasoning=decision["reasoning"],
        decision_summary=decision["summary"],
        trade_executed=decision["trade_executed"],
        tx_hash=decision["tx_hash"],
        tx_status=decision["tx_status"],
        execution_reason=decision["execution_reason"],
        gas_used=decision["gas_used"],
        gas_price_gwei=decision["gas_price_gwei"],
        errors=decision["errors"],
        status=decision["status"],
    )
