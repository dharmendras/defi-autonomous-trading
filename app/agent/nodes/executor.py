"""
Node 4 — Executor.

The only node that touches the blockchain. Receives the validated decision
from DecisionMaker and either executes a swap on Uniswap V3 Sepolia or
records a skip with the reason.

This separation is fundamental: the LLM cannot call contracts. Its output
is validated by the risk engine and this executor before any ETH moves.
All results (including skips) are persisted to the database.
"""

import logging
from datetime import datetime, timezone

from app.blockchain.uniswap_client import UniswapClient
from app.config import get_settings
from app.state.agent_state import AgentState

logger = logging.getLogger(__name__)
settings = get_settings()


def executor_node(state: AgentState) -> AgentState:
    """
    Execute the trading decision or record a skip with full reasoning.

    Skip conditions (in priority order):
    1. decision == "HOLD"
    2. circuit_breaker_active == True
    3. decision_confidence < 0.65
    4. risk_score > 0.7 (redundant safety check)
    5. position_size_eth <= 0

    On BUY/SELL: calls UniswapClient.execute_swap() and captures the result.
    On any execution exception: records failure, does NOT retry, logs to errors.
    Always: saves the full decision record to the database after this node.

    Args:
        state: AgentState with decision and risk fields populated.

    Returns:
        Updated AgentState with trade_executed, tx_hash, tx_status,
        gas_used, gas_price_gwei, and execution_reason populated.
    """
    logger.info(
        "Executor starting — decision=%s, confidence=%.2f",
        state["decision"],
        state["decision_confidence"],
    )

    # ── Skip checks ───────────────────────────────────────────────────────────
    skip_reason = _get_skip_reason(state)
    if skip_reason:
        state["trade_executed"] = False
        state["tx_hash"] = ""
        state["tx_status"] = "skipped"
        state["execution_reason"] = skip_reason
        state["gas_used"] = 0
        state["gas_price_gwei"] = 0.0
        logger.info("Executor skipped: %s", skip_reason)
        _save_to_database(state)
        state["status"] = "completed"
        return state

    # ── Execute trade ─────────────────────────────────────────────────────────
    try:
        uniswap = UniswapClient()
        result = uniswap.execute_swap(
            direction=state["decision"],
            amount_eth=state["position_size_eth"],
            max_slippage=settings.max_slippage_percent,
        )

        state["trade_executed"] = True
        state["tx_hash"] = result["tx_hash"]
        state["tx_status"] = result["status"]
        state["gas_used"] = result["gas_used"]
        state["gas_price_gwei"] = result["gas_price_gwei"]
        state["execution_reason"] = "Trade executed successfully"

        logger.info(
            "Executor: %s executed — tx=%s, gas=%d",
            state["decision"],
            state["tx_hash"],
            state["gas_used"],
        )

    except Exception as exc:
        error_entry = {
            "node": "executor",
            "error": str(exc),
            "time": datetime.now(timezone.utc).isoformat(),
        }
        state["errors"] = state.get("errors", []) + [error_entry]
        state["trade_executed"] = False
        state["tx_hash"] = ""
        state["tx_status"] = "failed"
        state["execution_reason"] = str(exc)
        state["gas_used"] = 0
        state["gas_price_gwei"] = 0.0
        logger.error("Executor trade failed: %s", exc, exc_info=True)

    # ── Persist decision to database ──────────────────────────────────────────
    _save_to_database(state)
    state["status"] = "completed"
    return state


def _get_skip_reason(state: AgentState) -> str:
    """
    Determine whether the trade should be skipped and why.

    Args:
        state: Current AgentState.

    Returns:
        Non-empty reason string if trade should be skipped, empty string to proceed.
    """
    if state["decision"] == "HOLD":
        return "Agent decided HOLD"

    if state.get("circuit_breaker_active", False):
        return "Circuit breaker is active — all trading halted"

    if state["decision_confidence"] < 0.65:
        return f"Confidence too low: {state['decision_confidence']:.2f} (minimum 0.65)"

    if state.get("risk_score", 1.0) > 0.7:
        return f"Risk score {state['risk_score']:.2f} exceeds 0.7 hard limit"

    if state.get("position_size_eth", 0.0) <= 0:
        return "Position size is zero — cannot execute trade"

    return ""


def _save_to_database(state: AgentState) -> None:
    """
    Persist the final AgentState to the decisions database.

    Runs the async repository save in a thread-safe manner, handling both
    running-loop and no-loop contexts. Failures here do not crash the agent.

    Args:
        state: Fully populated AgentState at end of cycle.
    """
    try:
        import asyncio
        from app.database.repository import DecisionRepository

        repo = DecisionRepository()

        try:
            loop = asyncio.get_event_loop()
            if loop.is_running():
                import concurrent.futures
                with concurrent.futures.ThreadPoolExecutor() as pool:
                    future = pool.submit(asyncio.run, repo.save_decision(state, 0.0))
                    future.result(timeout=10)
            else:
                loop.run_until_complete(repo.save_decision(state, 0.0))
        except RuntimeError:
            asyncio.run(repo.save_decision(state, 0.0))

        logger.debug("Decision saved to database — cycle_id=%s", state["cycle_id"])

    except Exception as exc:
        logger.error("Failed to save decision to database: %s", exc, exc_info=True)
