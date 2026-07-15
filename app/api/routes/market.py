"""
Market data API routes.

GET  /market/snapshot  — latest aggregated market snapshot
GET  /market/history   — last 20 price data points from decision history
"""

import logging

from fastapi import APIRouter

from app.api.schemas import MarketSnapshotResponse
from app.data.market_snapshot import MarketSnapshotAggregator
from app.database.repository import DecisionRepository

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/market", tags=["market"])


@router.get("/snapshot", response_model=MarketSnapshotResponse)
async def get_market_snapshot() -> MarketSnapshotResponse:
    """
    Return the current live market snapshot by fetching fresh data from all sources.

    This endpoint triggers a real-time data fetch (price feed, liquidity monitor,
    sentiment feed) — it does NOT read from the database. Each call is live.

    Returns:
        Current market conditions including ETH price, pool liquidity, and sentiment.
    """
    aggregator = MarketSnapshotAggregator()
    snapshot = aggregator.aggregate()

    return MarketSnapshotResponse(
        timestamp=snapshot.timestamp,
        eth_price_usd=snapshot.eth_price_usd,
        eth_price_change_1h=snapshot.eth_price_change_1h,
        price_source=snapshot.price_source,
        pool_liquidity_usd=snapshot.pool_liquidity_usd,
        volume_24h_usd=snapshot.volume_24h_usd,
        fear_greed_index=snapshot.fear_greed_index,
        sentiment_label=snapshot.sentiment_label,
        news_headlines=snapshot.news_headlines,
    )


@router.get("/history")
async def get_market_history(limit: int = 20) -> list:
    """
    Return historical price and sentiment data from past agent cycles.

    Reads from the decision database rather than fetching live data.
    Useful for charting price history and sentiment trends over time.

    Args:
        limit: Number of historical records to return (default 20, max 100).

    Returns:
        List of dicts with timestamp, eth_price_usd, fear_greed_index, decision.
    """
    limit = min(limit, 100)
    repo = DecisionRepository()
    decisions = await repo.get_recent_decisions(limit=limit)

    return [
        {
            "timestamp": d["timestamp"],
            "cycle_number": d["cycle_number"],
            "eth_price_usd": d["eth_price_usd"],
            "eth_price_change_1h": d["eth_price_change_1h"],
            "fear_greed_index": d["fear_greed_index"],
            "sentiment_label": d["sentiment_label"],
            "risk_score": d["risk_score"],
            "decision": d["decision"],
        }
        for d in decisions
    ]
