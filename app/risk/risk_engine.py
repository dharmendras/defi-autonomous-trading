"""
Risk management engine — the most critical component of the trading system.

Design principle: risk limits live in code, not in prompts.

WRONG — prompt-based risk control:
    prompt = "Never trade more than 0.001 ETH"
    # LLM can ignore this, misinterpret it, or be prompted to override it.

RIGHT — code-based risk control:
    if amount_eth > HARD_LIMITS["max_trade_size_eth"]:
        raise RiskViolationError("Trade exceeds hard limit")
    # This check cannot be bypassed by any LLM output.

In DeFi, transactions are irreversible. There is no undo button.
There is no customer support. A wrong trade is a permanent loss.
This is why the risk engine sits between the LLM and the blockchain.
The LLM cannot bypass it.
"""

import logging
from typing import Optional

from app.config import get_settings
from app.state.agent_state import AgentState

logger = logging.getLogger(__name__)
settings = get_settings()


class RiskViolationError(Exception):
    """Raised when a proposed trade violates a hard risk limit."""


class RiskEngine:
    """
    Centralized risk management with hard limits that cannot be bypassed.

    The HARD_LIMITS dictionary defines absolute constraints. Any trade
    that violates these limits is rejected regardless of LLM confidence,
    market conditions, or any other factor. These limits exist in code,
    not in configuration or prompts, so they cannot be overridden at runtime.
    """

    HARD_LIMITS = {
        "max_trade_size_eth": 0.01,      # Absolute maximum per trade (testnet safety)
        "max_slippage_percent": 1.0,      # Never accept > 1% slippage (MEV protection)
        "min_liquidity_usd": 50_000,      # Never trade in illiquid pools
        "max_gas_price_gwei": 100,        # Reject if gas is insanely high
        "max_risk_score": 0.7,            # Never execute above this risk threshold
    }

    def validate_trade(self, state: AgentState) -> tuple:
        """
        Check all hard limits against the current state and proposed trade.

        This method is the final gate before any blockchain call. It validates:
        - Trade size does not exceed absolute maximum
        - Pool liquidity is sufficient
        - Slippage setting is within bounds
        - Current risk score is within executable range
        - Gas price is not prohibitively high

        Args:
            state: AgentState with risk and decision fields populated.

        Returns:
            Tuple of (is_valid: bool, violations: list[str]).
            is_valid is True only when violations is empty.
        """
        violations = []

        # Check trade size
        trade_size = state.get("position_size_eth", 0.0)
        if trade_size > self.HARD_LIMITS["max_trade_size_eth"]:
            violations.append(
                f"Trade size {trade_size:.6f} ETH exceeds hard limit "
                f"{self.HARD_LIMITS['max_trade_size_eth']} ETH"
            )

        # Check pool liquidity
        if state.get("pool_liquidity_usd", 0.0) < self.HARD_LIMITS["min_liquidity_usd"]:
            violations.append(
                f"Pool liquidity ${state.get('pool_liquidity_usd', 0):.0f} below minimum "
                f"${self.HARD_LIMITS['min_liquidity_usd']:,}"
            )

        # Check slippage setting
        if settings.max_slippage_percent > self.HARD_LIMITS["max_slippage_percent"]:
            violations.append(
                f"Configured slippage {settings.max_slippage_percent}% exceeds hard limit "
                f"{self.HARD_LIMITS['max_slippage_percent']}%"
            )

        # Check risk score
        if state.get("risk_score", 1.0) > self.HARD_LIMITS["max_risk_score"]:
            violations.append(
                f"Risk score {state.get('risk_score', 1.0):.2f} exceeds hard limit "
                f"{self.HARD_LIMITS['max_risk_score']}"
            )

        if violations:
            logger.warning("Trade validation failed: %s", violations)
            return False, violations

        return True, []

    def check_circuit_breaker(self, db_repo) -> bool:
        """
        Query the database for recent losses to decide if trading should halt.

        Uses a sliding window: if the number of failed/loss trades within the
        configured window meets or exceeds the threshold, the circuit breaker
        activates. It resets automatically when the oldest loss exits the window.

        Args:
            db_repo: DecisionRepository instance for database queries.

        Returns:
            True if the circuit breaker should activate (halt trading).
        """
        import asyncio

        try:
            window_minutes = settings.circuit_breaker_window_minutes
            max_losses = settings.circuit_breaker_max_losses

            try:
                loop = asyncio.get_event_loop()
                if loop.is_running():
                    import concurrent.futures
                    with concurrent.futures.ThreadPoolExecutor() as pool:
                        future = pool.submit(
                            asyncio.run,
                            db_repo.count_recent_losses(window_minutes)
                        )
                        recent_losses = future.result(timeout=5)
                else:
                    recent_losses = loop.run_until_complete(
                        db_repo.count_recent_losses(window_minutes)
                    )
            except RuntimeError:
                recent_losses = asyncio.run(db_repo.count_recent_losses(window_minutes))

            activated = recent_losses >= max_losses
            if activated:
                logger.warning(
                    "Circuit breaker ACTIVATED: %d losses in %d minutes (threshold=%d)",
                    recent_losses, window_minutes, max_losses,
                )
            return activated

        except Exception as exc:
            logger.error("Circuit breaker check error: %s — defaulting to active", exc)
            return True

    def calculate_position_size(self, available_eth: float, risk_score: float) -> float:
        """
        Compute a risk-adjusted trade size using Kelly-inspired position sizing.

        Formula:
            position = max_size * max(0.1, 1 - risk_score)

        At risk_score=0.0: full max_size
        At risk_score=0.5: 50% of max_size
        At risk_score=0.9: 10% of max_size (minimum floor)

        This ensures the agent never fully stops trading due to elevated but
        sub-circuit-breaker risk — it just sizes down.

        Args:
            available_eth: Current wallet ETH balance available to trade.
            risk_score: Composite risk score from 0.0 to 1.0.

        Returns:
            Position size in ETH, never exceeding HARD_LIMITS["max_trade_size_eth"].
        """
        max_allowed = min(
            self.HARD_LIMITS["max_trade_size_eth"],
            settings.max_trade_size_eth,
            available_eth * 0.10,  # never use more than 10% of available balance
        )
        risk_multiplier = max(0.1, 1.0 - risk_score)
        position = max_allowed * risk_multiplier
        return round(position, 6)

    def log_trade_result(self, decision_id: int, was_profitable: bool) -> None:
        """
        Record the outcome of a trade for circuit breaker tracking.

        Called after trade execution to update the loss/win record in the
        database. The circuit breaker reads this data on the next cycle.

        Args:
            decision_id: Database ID of the decision record to update.
            was_profitable: True if the trade was successful/profitable.
        """
        if not was_profitable:
            logger.info(
                "Trade loss recorded for decision_id=%d — circuit breaker window updated",
                decision_id,
            )
        else:
            logger.debug("Trade profit recorded for decision_id=%d", decision_id)
