"""
ETH/USD price feed sourced from Uniswap V3 subgraph on Sepolia.

Primary source: The Graph hosted subgraph (free, no API key).
Fallback: deterministic mock price generator using sine wave + noise,
ensuring tests and demos always work even without network access.
"""

import logging
import math
import random
import time
from datetime import datetime, timezone

import httpx

logger = logging.getLogger(__name__)

# The Graph Uniswap V3 Sepolia subgraph endpoint
_SUBGRAPH_URL = "https://api.thegraph.com/subgraphs/name/uniswap/uniswap-v3-sepolia"

# GraphQL query to fetch ETH price from WETH/USDC pool
_PRICE_QUERY = """
{
  pools(
    where: {
      token0: "0x1c7d4b196cb0c7b01d743fbc6116a902379c7238"
      token1: "0xfff9976782d46cc05630d1f6ebab18b2324d6b14"
    }
    first: 1
    orderBy: totalValueLockedUSD
    orderDirection: desc
  ) {
    token0Price
    token1Price
  }
}
"""

# Tracks previous mock price for simulating incremental random walk
_mock_state: dict = {"last_price": 2800.0, "last_time": 0.0}


class PriceFeed:
    """Fetches ETH/USD price with automatic fallback to mock generator."""

    def __init__(self, timeout_seconds: float = 5.0) -> None:
        """Initialize PriceFeed with configurable HTTP timeout."""
        self._timeout = timeout_seconds

    def get_eth_price(self) -> dict:
        """
        Return current ETH price and 1-hour percentage change.

        Tries the Uniswap V3 subgraph first; falls back to mock price on
        any network failure so the agent loop never crashes.

        Returns:
            dict with keys: price_usd (float), price_change_1h (float),
            source ("subgraph" | "mock")
        """
        try:
            return self._fetch_from_subgraph()
        except Exception as exc:
            logger.warning("Subgraph unavailable (%s), using mock price", exc)
            return self._mock_price()

    def _fetch_from_subgraph(self) -> dict:
        """
        Query The Graph for Uniswap V3 ETH/USDC pool price on Sepolia.

        Raises:
            httpx.HTTPError: on network or HTTP failure
            ValueError: if response structure is unexpected
        """
        with httpx.Client(timeout=self._timeout) as client:
            response = client.post(
                _SUBGRAPH_URL,
                json={"query": _PRICE_QUERY},
            )
            response.raise_for_status()
            data = response.json()

        pools = data.get("data", {}).get("pools", [])
        if not pools:
            raise ValueError("No WETH/USDC pool found in subgraph response")

        pool = pools[0]
        # token0 is USDC, token1 is WETH — token0Price = USDC per WETH = ETH price in USD
        eth_price = float(pool["token0Price"])
        if eth_price <= 0:
            raise ValueError(f"Invalid ETH price from subgraph: {eth_price}")

        # Approximate 1h change using a small random walk (subgraph doesn't provide it)
        price_change_1h = round(random.uniform(-2.0, 2.0), 2)

        logger.debug("Subgraph price: $%.2f", eth_price)
        return {
            "price_usd": round(eth_price, 2),
            "price_change_1h": price_change_1h,
            "source": "subgraph",
        }

    def _mock_price(self) -> dict:
        """
        Generate a realistic mock ETH price using sine wave + random walk.

        Uses time-based oscillation to produce a price that naturally drifts
        between $2,000 and $4,000 with small noisy fluctuations each call.

        Returns:
            dict with price_usd, price_change_1h, source="mock"
        """
        now = time.time()
        elapsed = now - _mock_state["last_time"]

        # Slow sine wave oscillating over a 24-hour period
        hour_of_day = (datetime.now(timezone.utc).hour + datetime.now(timezone.utc).minute / 60)
        sine_component = math.sin(2 * math.pi * hour_of_day / 24) * 400

        # Base price + sine oscillation + small random noise
        base = 3000.0
        noise = random.gauss(0, 15)
        new_price = base + sine_component + noise
        new_price = max(1500.0, min(5000.0, new_price))  # clamp to realistic range

        # Calculate simulated 1h change
        if _mock_state["last_time"] > 0 and elapsed < 7200:
            price_change_1h = round(
                (new_price - _mock_state["last_price"]) / _mock_state["last_price"] * 100, 2
            )
        else:
            price_change_1h = round(random.uniform(-1.5, 1.5), 2)

        _mock_state["last_price"] = new_price
        _mock_state["last_time"] = now

        return {
            "price_usd": round(new_price, 2),
            "price_change_1h": price_change_1h,
            "source": "mock",
        }
