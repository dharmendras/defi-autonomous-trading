"""
Node 2 — Risk Evaluator.

Runs pure-Python risk checks (no LLM) on market data to compute a composite
risk score, identify triggered risk flags, and determine whether the circuit
breaker should halt trading. Position size is also calculated here.

Design principle: risk limits live in code, not in prompts. This node runs
BEFORE the LLM and its output constrains what the LLM can recommend.
"""

import logging
from datetime import datetime, timezone

from app.config import get_settings
from app.state.agent_state import AgentState

logger = logging.getLogger(__name__)

settings = get_settings()


def risk_evaluator_node(state: AgentState) -> AgentState:
    """
    Compute risk score, identify risk flags, and enforce circuit breaker.

    Risk scoring rules (additive, capped at 1.0):
    - HIGH_VOLATILITY:    abs(price_change_1h) > 3%        → +0.30
    - LOW_LIQUIDITY:      pool_liquidity_usd < 100,000      → +0.40
    - EXTREME_SENTIMENT:  fear_greed < 15 or > 85           → +0.20
    - CIRCUIT_BREAKER:    >= MAX_LOSSES in window            → +1.00 (ensures block)

    Position size is reduced proportionally as risk increases:
        position = MAX_TRADE_SIZE * max(0.1, 1 - risk_score)

    Args:
        state: AgentState populated by SignalCollector.

    Returns:
        Updated AgentState with risk_score, risk_flags, circuit_breaker_active,
        and position_size_eth populated.
    """
    logger.info("RiskEvaluator starting — ETH=$%.2f", state["eth_price_usd"])

    risk_score = 0.0
    risk_flags = []

    try:
        # ── Rule 1: High price volatility ────────────────────────────────────
        if abs(state["eth_price_change_1h"]) > 3.0:
            risk_flags.append("HIGH_VOLATILITY")
            risk_score += 0.30
            logger.debug(
                "HIGH_VOLATILITY flag: 1h change = %+.2f%%",
                state["eth_price_change_1h"],
            )

        # ── Rule 2: Low pool liquidity ────────────────────────────────────────
        if state["pool_liquidity_usd"] < 100_000:
            risk_flags.append("LOW_LIQUIDITY")
            risk_score += 0.40
            logger.debug(
                "LOW_LIQUIDITY flag: pool=$%.0f", state["pool_liquidity_usd"]
            )

        # ── Rule 3: Extreme market sentiment ─────────────────────────────────
        if state["fear_greed_index"] < 15 or state["fear_greed_index"] > 85:
            risk_flags.append("EXTREME_SENTIMENT")
            risk_score += 0.20
            logger.debug(
                "EXTREME_SENTIMENT flag: F&G=%d", state["fear_greed_index"]
            )

        # ── Rule 4: Circuit breaker check ─────────────────────────────────────
        circuit_breaker_active = _check_circuit_breaker()
        if circuit_breaker_active:
            risk_flags.append("CIRCUIT_BREAKER")
            risk_score += 1.0  # Guarantees risk_score > 0.7, blocking all trades

        # ── Finalize risk score ───────────────────────────────────────────────
        risk_score = min(1.0, risk_score)

        # ── Calculate position size (Kelly-inspired, risk-adjusted) ──────────
        max_size = settings.max_trade_size_eth
        # Reduce position as risk increases; minimum 10% of max at extreme risk
        risk_multiplier = max(0.1, 1.0 - risk_score)
        position_size_eth = round(max_size * risk_multiplier, 6)

        state["risk_score"] = round(risk_score, 3)
        state["risk_flags"] = risk_flags
        state["circuit_breaker_active"] = circuit_breaker_active
        state["position_size_eth"] = position_size_eth

        logger.info(
            "RiskEvaluator complete — score=%.2f, flags=%s, position=%.6fETH, CB=%s",
            risk_score,
            risk_flags or "None",
            position_size_eth,
            circuit_breaker_active,
        )

    except Exception as exc:
        error_entry = {
            "node": "risk_evaluator",
            "error": str(exc),
            "time": datetime.now(timezone.utc).isoformat(),
        }
        state["errors"] = state.get("errors", []) + [error_entry]
        state["risk_score"] = 1.0  # Assume maximum risk on failure
        state["risk_flags"] = ["RISK_EVALUATOR_ERROR"]
        state["circuit_breaker_active"] = True  # Block trading if risk check failed
        state["position_size_eth"] = 0.0
        logger.error("RiskEvaluator failed: %s", exc, exc_info=True)

    return state


def _check_circuit_breaker() -> bool:
    """
    Check whether the circuit breaker should activate based on recent losses.

    Queries the decision database for failed/loss trades within the configured
    sliding time window. If the count meets or exceeds the threshold, trading
    is halted until the window passes.

    Returns:
        True if the circuit breaker should activate, False otherwise.
    """
    try:
        import asyncio
        from app.database.repository import DecisionRepository

        repo = DecisionRepository()
        window_minutes = settings.circuit_breaker_window_minutes
        max_losses = settings.circuit_breaker_max_losses

        # Run async DB query in the synchronous node context
        try:
            loop = asyncio.get_event_loop()
            if loop.is_running():
                import concurrent.futures
                with concurrent.futures.ThreadPoolExecutor() as pool:
                    future = pool.submit(
                        asyncio.run,
                        repo.count_recent_losses(window_minutes)
                    )
                    recent_losses = future.result(timeout=5)
            else:
                recent_losses = loop.run_until_complete(
                    repo.count_recent_losses(window_minutes)
                )
        except RuntimeError:
            recent_losses = asyncio.run(repo.count_recent_losses(window_minutes))

        if recent_losses >= max_losses:
            logger.warning(
                "Circuit breaker ACTIVE: %d losses in last %d minutes (limit=%d)",
                recent_losses,
                window_minutes,
                max_losses,
            )
            return True

        return False

    except Exception as exc:
        logger.warning("Circuit breaker check failed (%s) — defaulting to inactive", exc)
        return False
