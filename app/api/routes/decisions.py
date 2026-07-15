"""
Decision history API routes.

GET  /decisions              — last 20 decisions (paginated)
GET  /decisions/latest       — most recent decision
GET  /decisions/stats        — BUY/SELL/HOLD counts and win rate
GET  /decisions/{id}         — single decision with full reasoning
"""

import logging

from fastapi import APIRouter, HTTPException, Query

from app.api.schemas import DecisionDetail, DecisionListResponse, DecisionSummary
from app.database.repository import DecisionRepository

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/decisions", tags=["decisions"])


@router.get("/latest", response_model=DecisionDetail)
async def get_latest_decision() -> DecisionDetail:
    """
    Return the most recent agent decision with full details.

    Returns 404 if no decisions have been recorded yet.
    """
    repo = DecisionRepository()
    decision = await repo.get_latest_decision()
    if not decision:
        raise HTTPException(status_code=404, detail="No decisions recorded yet")
    return DecisionDetail(**decision)


@router.get("/stats")
async def get_decision_stats() -> dict:
    """
    Return aggregate decision statistics: counts, win rate, and trade outcomes.

    Always returns 200 with zero counts if no data exists.
    """
    repo = DecisionRepository()
    return await repo.get_stats()


@router.get("", response_model=DecisionListResponse)
async def list_decisions(
    limit: int = Query(default=20, ge=1, le=100),
    page: int = Query(default=1, ge=1),
) -> DecisionListResponse:
    """
    Return paginated list of recent decisions in reverse chronological order.

    Args:
        limit: Number of records per page (1–100, default 20).
        page: Page number (1-indexed, default 1).

    Returns:
        Paginated decision list with total count.
    """
    repo = DecisionRepository()
    decisions = await repo.get_recent_decisions(limit=limit)
    stats = await repo.get_stats()

    summaries = [
        DecisionSummary(
            id=d["id"],
            cycle_id=d["cycle_id"],
            cycle_number=d["cycle_number"],
            timestamp=d["timestamp"],
            eth_price_usd=d["eth_price_usd"],
            fear_greed_index=d["fear_greed_index"],
            risk_score=d["risk_score"],
            decision=d["decision"],
            confidence=d["confidence"],
            summary=d["summary"],
            trade_executed=d["trade_executed"],
            tx_status=d["tx_status"],
            cycle_latency_ms=d["cycle_latency_ms"],
        )
        for d in decisions
    ]

    return DecisionListResponse(
        decisions=summaries,
        total=stats["total_cycles"],
        page=page,
        limit=limit,
    )


@router.get("/{decision_id}", response_model=DecisionDetail)
async def get_decision(decision_id: int) -> DecisionDetail:
    """
    Return a single decision record with full reasoning and execution details.

    Args:
        decision_id: Integer primary key of the decision.

    Returns 404 if the decision does not exist.
    """
    repo = DecisionRepository()
    decision = await repo.get_decision(decision_id)
    if not decision:
        raise HTTPException(
            status_code=404,
            detail=f"Decision {decision_id} not found",
        )
    return DecisionDetail(**decision)
