"""
Market sentiment feed providing fear/greed index and mock news headlines.

In production, this module would call the Alternative.me Fear & Greed API
and a news aggregator API. For this POC, the index is deterministically
generated from time-of-day and day-of-week to produce realistic variation
without requiring any external API keys.
"""

import logging
import math
import random
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

# Headlines categorized by market sentiment level
_BEARISH_HEADLINES = [
    "SEC launches new investigation into DeFi protocols",
    "Ethereum sees $200M in liquidations as price drops",
    "Major exchange reports $50M hack — funds at risk",
    "Crypto lending platform pauses withdrawals",
    "On-chain data shows whale wallets selling heavily",
    "Regulatory crackdown fears grip crypto markets",
    "DeFi TVL drops 18% in 24 hours amid market panic",
    "Bitcoin miners capitulating as hash rate drops",
]

_NEUTRAL_HEADLINES = [
    "Ethereum gas fees hit 6-month low",
    "Uniswap V4 upgrade timeline confirmed for Q3",
    "DeFi TVL recovers to $80B after last week's dip",
    "Layer 2 networks record new transaction highs",
    "Stablecoin supply stable amid mixed market signals",
    "On-chain metrics show mixed signals for ETH",
    "Crypto trading volumes return to weekly average",
    "Protocol governance votes show rising participation",
]

_BULLISH_HEADLINES = [
    "BlackRock files for spot ETH ETF — approval expected",
    "Institutional crypto holdings reach all-time high",
    "Ethereum developer activity surges to record levels",
    "Major bank announces tokenized bond issuance on ETH",
    "DeFi protocol TVL hits $120B — new all-time high",
    "Layer 2 adoption accelerates with 5M daily active users",
    "Crypto friendly regulation passes in major economy",
    "Ethereum staking yield attracts institutional capital",
]


class SentimentFeed:
    """Provides market sentiment signals using time-based simulation."""

    def get_sentiment(self) -> dict:
        """
        Return current fear/greed index and contextual news headlines.

        Simulates the Alternative.me Fear & Greed Index using time-based
        oscillation with random noise. The index naturally drifts through
        different sentiment zones over the course of the day and week.

        Returns:
            dict with keys: fear_greed_index (int 0-100),
            sentiment_label (str), headlines (list[str])
        """
        fear_greed = self._calculate_fear_greed_index()
        sentiment_label = self._get_sentiment_label(fear_greed)
        headlines = self._generate_news_headlines(fear_greed)

        logger.debug("Sentiment: %d/100 (%s)", fear_greed, sentiment_label)
        return {
            "fear_greed_index": fear_greed,
            "sentiment_label": sentiment_label,
            "headlines": headlines,
        }

    def _calculate_fear_greed_index(self) -> int:
        """
        Derive a realistic fear/greed index from the current time.

        Uses a combination of:
        - Hour-of-day sine wave (markets tend bearish at night, bullish mid-day)
        - Day-of-week offset (weekends skew slightly bearish)
        - Gaussian noise for natural variation

        Returns:
            Integer 0–100 representing current market sentiment.
        """
        now = datetime.now(timezone.utc)
        hour = now.hour + now.minute / 60.0
        day_of_week = now.weekday()  # 0=Monday, 6=Sunday

        # Base oscillation: peaks at 14:00 UTC (~65), troughs at 02:00 UTC (~35)
        hour_component = math.sin(2 * math.pi * (hour - 8) / 24) * 20

        # Day-of-week: weekends slightly more fearful
        day_component = -5 if day_of_week >= 5 else 0

        # Base index centered at 50 (neutral)
        raw = 50 + hour_component + day_component + random.gauss(0, 8)
        clamped = max(0, min(100, int(round(raw))))
        return clamped

    @staticmethod
    def _get_sentiment_label(fear_greed: int) -> str:
        """
        Map a numeric fear/greed index to its category label.

        Args:
            fear_greed: Integer 0–100 from _calculate_fear_greed_index.

        Returns:
            One of: "extreme_fear", "fear", "neutral", "greed", "extreme_greed"
        """
        if fear_greed <= 20:
            return "extreme_fear"
        elif fear_greed <= 40:
            return "fear"
        elif fear_greed <= 60:
            return "neutral"
        elif fear_greed <= 80:
            return "greed"
        else:
            return "extreme_greed"

    @staticmethod
    def _generate_news_headlines(fear_greed: int) -> list:
        """
        Select 3 contextually appropriate mock news headlines.

        Headline pool is chosen based on sentiment zone:
        - 0–30: bearish headlines about regulation, hacks, crashes
        - 31–60: mixed headlines about adoption, protocol updates
        - 61–100: bullish headlines about ETFs, institutional adoption

        Args:
            fear_greed: Current fear/greed index 0–100.

        Returns:
            List of 3 headline strings.
        """
        if fear_greed <= 30:
            pool = _BEARISH_HEADLINES
        elif fear_greed <= 60:
            pool = _NEUTRAL_HEADLINES
        else:
            pool = _BULLISH_HEADLINES

        # Mix in one headline from an adjacent sentiment pool for realism
        if fear_greed > 30 and fear_greed <= 60:
            if fear_greed > 45:
                adjacent = _BULLISH_HEADLINES
            else:
                adjacent = _BEARISH_HEADLINES
            combined = pool + random.sample(adjacent, 1)
        else:
            combined = pool

        return random.sample(combined, min(3, len(combined)))
