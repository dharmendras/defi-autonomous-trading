"""
Market snapshot aggregator.

Collects signals from all data sources concurrently and merges them into
a single MarketSnapshot dataclass. Also formats the snapshot as LLM-ready
context text for the DecisionMaker node.
"""

import asyncio
import logging
import time
from dataclasses import dataclass
from datetime import datetime, timezone

from app.data.liquidity_monitor import LiquidityMonitor
from app.data.price_feed import PriceFeed
from app.data.sentiment_feed import SentimentFeed

logger = logging.getLogger(__name__)


@dataclass
class MarketSnapshot:
    """Aggregated view of all market signals at a point in time."""

    timestamp: str
    eth_price_usd: float
    eth_price_change_1h: float
    price_source: str
    pool_liquidity_usd: float
    volume_24h_usd: float
    pool_address: str
    fear_greed_index: int
    sentiment_label: str
    news_headlines: list
    aggregation_latency_ms: float


class MarketSnapshotAggregator:
    """Concurrently fetches all market signals and merges them into a snapshot."""

    def __init__(self, web3_client=None) -> None:
        """
        Initialize with optional Web3Client for on-chain liquidity reads.

        Args:
            web3_client: Web3Client instance passed to LiquidityMonitor.
        """
        self._price_feed = PriceFeed()
        self._liquidity_monitor = LiquidityMonitor(web3_client=web3_client)
        self._sentiment_feed = SentimentFeed()

    def aggregate(self) -> MarketSnapshot:
        """
        Fetch all data sources concurrently and return a unified snapshot.

        Uses asyncio.gather internally to parallelize I/O-bound feed calls.
        Each feed has its own fallback so the aggregate never raises.

        Returns:
            MarketSnapshot with all fields populated.
        """
        start = time.perf_counter()

        try:
            loop = asyncio.get_event_loop()
            if loop.is_running():
                # Inside an async context — use thread executor to avoid blocking
                import concurrent.futures
                with concurrent.futures.ThreadPoolExecutor() as pool:
                    price_future = pool.submit(self._price_feed.get_eth_price)
                    liquidity_future = pool.submit(self._liquidity_monitor.get_pool_stats)
                    sentiment_future = pool.submit(self._sentiment_feed.get_sentiment)

                    price_data = price_future.result(timeout=10)
                    liquidity_data = liquidity_future.result(timeout=10)
                    sentiment_data = sentiment_future.result(timeout=10)
            else:
                price_data, liquidity_data, sentiment_data = loop.run_until_complete(
                    self._gather_all()
                )
        except Exception as exc:
            logger.error("Aggregate gather failed: %s", exc)
            price_data = self._price_feed._mock_price()
            liquidity_data = self._liquidity_monitor._mock_pool_stats()
            sentiment_data = self._sentiment_feed.get_sentiment()

        latency_ms = (time.perf_counter() - start) * 1000
        logger.info(
            "MarketSnapshot aggregated in %.0fms — ETH=$%.2f, F&G=%d, Liquidity=$%.0f",
            latency_ms,
            price_data["price_usd"],
            sentiment_data["fear_greed_index"],
            liquidity_data["liquidity_usd"],
        )

        return MarketSnapshot(
            timestamp=datetime.now(timezone.utc).isoformat(),
            eth_price_usd=price_data["price_usd"],
            eth_price_change_1h=price_data["price_change_1h"],
            price_source=price_data["source"],
            pool_liquidity_usd=liquidity_data["liquidity_usd"],
            volume_24h_usd=liquidity_data["volume_24h_usd"],
            pool_address=liquidity_data["pool_address"],
            fear_greed_index=sentiment_data["fear_greed_index"],
            sentiment_label=sentiment_data["sentiment_label"],
            news_headlines=sentiment_data["headlines"],
            aggregation_latency_ms=round(latency_ms, 1),
        )

    async def _gather_all(self) -> tuple:
        """Run all three sync feed methods concurrently via asyncio executor."""
        loop = asyncio.get_event_loop()
        results = await asyncio.gather(
            loop.run_in_executor(None, self._price_feed.get_eth_price),
            loop.run_in_executor(None, self._liquidity_monitor.get_pool_stats),
            loop.run_in_executor(None, self._sentiment_feed.get_sentiment),
            return_exceptions=True,
        )
        return results

    @staticmethod
    def to_llm_context(snapshot: MarketSnapshot) -> str:
        """
        Format a MarketSnapshot as clean text for LLM consumption.

        Produces a structured, human-readable block that the LLM can
        parse reliably without needing to interpret raw JSON.

        Args:
            snapshot: A fully populated MarketSnapshot.

        Returns:
            Multi-line string ready for inclusion in an LLM prompt.
        """
        change_sign = "+" if snapshot.eth_price_change_1h >= 0 else ""
        headlines_block = "\n".join(f'  - "{h}"' for h in snapshot.news_headlines)

        return (
            f"MARKET SNAPSHOT — {snapshot.timestamp}\n"
            f"{'=' * 42}\n"
            f"ETH Price:        ${snapshot.eth_price_usd:,.2f} "
            f"({change_sign}{snapshot.eth_price_change_1h:.2f}% last hour)\n"
            f"Pool Liquidity:   ${snapshot.pool_liquidity_usd:,.0f} USD\n"
            f"24h Volume:       ${snapshot.volume_24h_usd:,.0f} USD\n"
            f"Fear/Greed Index: {snapshot.fear_greed_index}/100 "
            f"({snapshot.sentiment_label.replace('_', ' ').title()})\n"
            f"\nRecent Headlines:\n{headlines_block}"
        )
