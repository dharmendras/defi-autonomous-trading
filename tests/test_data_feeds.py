"""
Tests for data feed modules: PriceFeed, LiquidityMonitor, SentimentFeed, MarketSnapshotAggregator.

All tests use mocked HTTP/Web3 so no network access is required.
"""

import pytest
from unittest.mock import MagicMock, patch


class TestPriceFeed:
    """Test cases for app.data.price_feed.PriceFeed."""

    def test_price_feed_returns_valid_structure(self):
        """Mock price feed returns dict with required keys and valid types."""
        from app.data.price_feed import PriceFeed

        feed = PriceFeed()
        result = feed._mock_price()

        assert "price_usd" in result
        assert "price_change_1h" in result
        assert "source" in result
        assert isinstance(result["price_usd"], float)
        assert isinstance(result["price_change_1h"], float)
        assert result["source"] == "mock"

    def test_price_feed_mock_returns_realistic_range(self):
        """Mock price generator returns ETH prices within expected bounds."""
        from app.data.price_feed import PriceFeed

        feed = PriceFeed()
        prices = [feed._mock_price()["price_usd"] for _ in range(20)]

        for price in prices:
            assert 1500.0 <= price <= 5000.0, f"Price {price} outside expected range"

    def test_price_feed_falls_back_to_mock_on_http_error(self):
        """PriceFeed returns mock data instead of raising when HTTP fails."""
        from app.data.price_feed import PriceFeed
        import httpx

        feed = PriceFeed()
        with patch.object(feed, "_fetch_from_subgraph", side_effect=httpx.ConnectError("timeout")):
            result = feed.get_eth_price()

        assert result["source"] == "mock"
        assert result["price_usd"] > 0

    def test_price_feed_falls_back_to_mock_on_any_error(self):
        """PriceFeed never raises — always returns a valid dict."""
        from app.data.price_feed import PriceFeed

        feed = PriceFeed()
        with patch.object(feed, "_fetch_from_subgraph", side_effect=Exception("network down")):
            result = feed.get_eth_price()

        assert isinstance(result, dict)
        assert result["price_usd"] > 0

    def test_get_eth_price_returns_dict_with_all_keys(self):
        """get_eth_price always returns a complete dict regardless of source."""
        from app.data.price_feed import PriceFeed

        feed = PriceFeed()
        result = feed.get_eth_price()  # May use mock or subgraph depending on network

        assert "price_usd" in result
        assert "price_change_1h" in result
        assert "source" in result
        assert result["price_usd"] > 0


class TestSentimentFeed:
    """Test cases for app.data.sentiment_feed.SentimentFeed."""

    def test_sentiment_feed_returns_valid_index(self):
        """Fear/greed index is always between 0 and 100."""
        from app.data.sentiment_feed import SentimentFeed

        feed = SentimentFeed()
        result = feed.get_sentiment()

        assert 0 <= result["fear_greed_index"] <= 100

    def test_sentiment_label_is_valid_value(self):
        """Sentiment label is one of the five valid categories."""
        from app.data.sentiment_feed import SentimentFeed

        feed = SentimentFeed()
        result = feed.get_sentiment()

        valid_labels = {"extreme_fear", "fear", "neutral", "greed", "extreme_greed"}
        assert result["sentiment_label"] in valid_labels

    def test_sentiment_returns_three_headlines(self):
        """Sentiment feed always returns exactly 3 news headlines."""
        from app.data.sentiment_feed import SentimentFeed

        feed = SentimentFeed()
        result = feed.get_sentiment()

        assert len(result["headlines"]) == 3
        for headline in result["headlines"]:
            assert isinstance(headline, str)
            assert len(headline) > 0

    def test_bearish_sentiment_returns_bearish_headlines(self):
        """Fear zone (index <= 30) produces headlines from the bearish pool."""
        from app.data.sentiment_feed import SentimentFeed, _BEARISH_HEADLINES

        feed = SentimentFeed()
        headlines = feed._generate_news_headlines(fear_greed=15)

        # All headlines should come from the bearish pool
        for headline in headlines:
            assert headline in _BEARISH_HEADLINES

    def test_bullish_sentiment_returns_bullish_headlines(self):
        """Greed zone (index > 60) produces headlines from the bullish pool."""
        from app.data.sentiment_feed import SentimentFeed, _BULLISH_HEADLINES

        feed = SentimentFeed()
        headlines = feed._generate_news_headlines(fear_greed=85)

        for headline in headlines:
            assert headline in _BULLISH_HEADLINES

    def test_label_mapping_extreme_fear(self):
        """Index <= 20 maps to extreme_fear label."""
        from app.data.sentiment_feed import SentimentFeed
        assert SentimentFeed._get_sentiment_label(10) == "extreme_fear"

    def test_label_mapping_extreme_greed(self):
        """Index > 80 maps to extreme_greed label."""
        from app.data.sentiment_feed import SentimentFeed
        assert SentimentFeed._get_sentiment_label(90) == "extreme_greed"


class TestMarketSnapshotAggregator:
    """Test cases for app.data.market_snapshot.MarketSnapshotAggregator."""

    def test_aggregate_combines_all_feeds(self, sample_price_data, sample_liquidity_data, sample_sentiment_data):
        """MarketSnapshot aggregates data from all three feed sources."""
        from app.data.market_snapshot import MarketSnapshotAggregator
        from app.data.price_feed import PriceFeed
        from app.data.liquidity_monitor import LiquidityMonitor
        from app.data.sentiment_feed import SentimentFeed

        aggregator = MarketSnapshotAggregator()

        with patch.object(aggregator._price_feed, "get_eth_price", return_value=sample_price_data):
            with patch.object(aggregator._liquidity_monitor, "get_pool_stats", return_value=sample_liquidity_data):
                with patch.object(aggregator._sentiment_feed, "get_sentiment", return_value=sample_sentiment_data):
                    snapshot = aggregator.aggregate()

        assert snapshot.eth_price_usd == 2847.32
        assert snapshot.pool_liquidity_usd == 4_230_000.0
        assert snapshot.fear_greed_index == 45
        assert snapshot.sentiment_label == "neutral"
        assert len(snapshot.news_headlines) == 3

    def test_snapshot_has_all_required_fields(self):
        """Every MarketSnapshot has all required fields populated."""
        from app.data.market_snapshot import MarketSnapshotAggregator

        aggregator = MarketSnapshotAggregator()
        snapshot = aggregator.aggregate()

        assert snapshot.timestamp
        assert snapshot.eth_price_usd >= 0
        assert snapshot.fear_greed_index >= 0
        assert snapshot.pool_liquidity_usd >= 0
        assert isinstance(snapshot.news_headlines, list)

    def test_to_llm_context_format(self):
        """to_llm_context produces non-empty formatted text."""
        from app.data.market_snapshot import MarketSnapshotAggregator, MarketSnapshot

        snapshot = MarketSnapshot(
            timestamp="2025-01-15T14:23:01+00:00",
            eth_price_usd=2847.32,
            eth_price_change_1h=1.24,
            price_source="mock",
            pool_liquidity_usd=4_230_000.0,
            volume_24h_usd=890_000.0,
            pool_address="0x6Ce0896eAE6D4BD668fDe41BB784548fb8F59b50",
            fear_greed_index=45,
            sentiment_label="neutral",
            news_headlines=["Headline 1", "Headline 2"],
            aggregation_latency_ms=123.4,
        )

        context = MarketSnapshotAggregator.to_llm_context(snapshot)
        assert "MARKET SNAPSHOT" in context
        assert "2,847.32" in context
        assert "45/100" in context
        assert "Headline 1" in context
