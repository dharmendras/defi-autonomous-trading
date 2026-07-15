"""
Node 1 — Signal Collector.

Gathers all market data (price, liquidity, sentiment) and populates the
market data section of AgentState. This is always the first node to run
so that all downstream nodes (risk, decision, execution) have real data.
"""

import logging
from datetime import datetime, timezone

from app.data.market_snapshot import MarketSnapshotAggregator
from app.state.agent_state import AgentState

logger = logging.getLogger(__name__)


def signal_collector_node(state: AgentState) -> AgentState:
    """
    Aggregate all market signals and populate AgentState with current data.

    Calls PriceFeed, LiquidityMonitor, and SentimentFeed concurrently.
    If any source fails, the individual feed falls back to mock values
    so this node never fails entirely.

    On a complete data collection failure (all feeds return zeros), errors
    are logged to state["errors"] and the conditional edge in graph.py
    routes to END rather than continuing.

    Args:
        state: Initial AgentState with cycle metadata populated.

    Returns:
        Updated AgentState with all market data fields set.
    """
    logger.info("SignalCollector starting — cycle #%d", state["cycle_number"])

    try:
        aggregator = MarketSnapshotAggregator()
        snapshot = aggregator.aggregate()

        state["eth_price_usd"] = snapshot.eth_price_usd
        state["eth_price_change_1h"] = snapshot.eth_price_change_1h
        state["pool_liquidity_usd"] = snapshot.pool_liquidity_usd
        state["volume_24h_usd"] = snapshot.volume_24h_usd
        state["fear_greed_index"] = snapshot.fear_greed_index
        state["sentiment_label"] = snapshot.sentiment_label
        state["news_headlines"] = snapshot.news_headlines

        logger.info(
            "SignalCollector complete — ETH=$%.2f (%+.2f%%), F&G=%d (%s), Liquidity=$%.0f",
            snapshot.eth_price_usd,
            snapshot.eth_price_change_1h,
            snapshot.fear_greed_index,
            snapshot.sentiment_label,
            snapshot.pool_liquidity_usd,
        )

    except Exception as exc:
        error_entry = {
            "node": "signal_collector",
            "error": str(exc),
            "time": datetime.now(timezone.utc).isoformat(),
        }
        state["errors"] = state.get("errors", []) + [error_entry]
        logger.error("SignalCollector failed: %s", exc, exc_info=True)

        # Keep defaults (all zeros) — conditional edge will route to END if price == 0

    return state
