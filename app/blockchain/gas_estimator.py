"""
Gas estimation and trade profitability checks for Sepolia transactions.

Before executing any swap, the agent verifies that the expected trade value
covers gas costs by at least 10x. This prevents trades where gas consumes
most or all of the potential gain — a real problem during network congestion.
"""

import logging

from app.config import get_settings

logger = logging.getLogger(__name__)
settings = get_settings()

# Approximate gas units for a Uniswap V3 exactInputSingle swap
_UNISWAP_V3_SWAP_GAS_UNITS = 180_000

# Gas price safety buffer: add 10% above current network gas price
_GAS_PRICE_BUFFER_PERCENT = 0.10

# Minimum trade-size to gas-cost ratio for a trade to proceed
_MIN_TRADE_TO_GAS_RATIO = 10.0


class GasEstimator:
    """Estimates transaction costs and validates trade profitability."""

    def __init__(self, web3_client=None) -> None:
        """
        Initialize with optional Web3Client.

        Args:
            web3_client: Web3Client instance. If None, gas price is simulated.
        """
        self._web3_client = web3_client

    def estimate_trade_cost_eth(self, gas_units: int = _UNISWAP_V3_SWAP_GAS_UNITS) -> float:
        """
        Estimate the ETH cost of a transaction at current gas prices.

        Args:
            gas_units: Estimated gas consumption for the transaction.

        Returns:
            Expected ETH cost as a float.
        """
        gas_price_wei = self.get_recommended_gas_price()
        cost_wei = gas_units * gas_price_wei
        cost_eth = cost_wei / 1e18
        logger.debug(
            "Gas estimate: %d units × %d wei = %.6f ETH",
            gas_units, gas_price_wei, cost_eth,
        )
        return cost_eth

    def is_trade_profitable(self, trade_size_eth: float, gas_cost_eth: float) -> bool:
        """
        Return True only if trade size exceeds gas cost by the minimum ratio.

        The 10x rule: trade must be at least 10x the gas cost, otherwise the
        overhead erodes too much of the expected value.

        Args:
            trade_size_eth: Size of the proposed trade in ETH.
            gas_cost_eth: Estimated gas cost in ETH.

        Returns:
            True if the trade is worth executing from a cost perspective.
        """
        if gas_cost_eth <= 0:
            return True

        ratio = trade_size_eth / gas_cost_eth
        is_profitable = ratio >= _MIN_TRADE_TO_GAS_RATIO

        if not is_profitable:
            logger.warning(
                "Trade unprofitable: size=%.6fETH, gas=%.6fETH, ratio=%.1fx (min %.0fx)",
                trade_size_eth, gas_cost_eth, ratio, _MIN_TRADE_TO_GAS_RATIO,
            )

        return is_profitable

    def get_recommended_gas_price(self) -> int:
        """
        Return the recommended gas price in wei, with a 10% safety buffer.

        Returns:
            Gas price in wei as an integer.
        """
        try:
            if self._web3_client and self._web3_client.is_connected():
                base_gwei = self._web3_client.get_gas_price()
                base_wei = int(base_gwei * 1e9)
            else:
                # Sepolia testnet typical gas price: 1–5 gwei
                base_wei = int(3 * 1e9)

        except Exception as exc:
            logger.warning("Gas price fetch failed (%s) — using 3 gwei default", exc)
            base_wei = int(3 * 1e9)

        recommended = int(base_wei * (1 + _GAS_PRICE_BUFFER_PERCENT))
        logger.debug("Recommended gas price: %d wei (%.2f gwei)", recommended, recommended / 1e9)
        return recommended
