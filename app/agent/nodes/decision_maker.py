"""
Node 3 — Decision Maker.

Uses LLaMA 3 70B via Groq to reason over market signals and risk evaluation,
then outputs a structured trading decision (BUY / SELL / HOLD).

Critical design: the LLM outputs a JSON decision object. It does NOT call
the blockchain. The Executor node reads the decision and executes it.
This separation ensures LLM output is always validated before any on-chain action.
"""

import json
import logging
import re
from datetime import datetime, timezone

from app.llm.groq_client import GroqClient
from app.llm.prompts import build_decision_prompt, DECISION_SYSTEM_PROMPT
from app.data.market_snapshot import MarketSnapshot, MarketSnapshotAggregator
from app.state.agent_state import AgentState

logger = logging.getLogger(__name__)


def decision_maker_node(state: AgentState) -> AgentState:
    """
    Use LLaMA 3 70B to reason about market signals and produce a trade decision.

    Short-circuits to HOLD (without LLM call) when:
    - circuit_breaker_active is True
    - risk_score > 0.7

    Otherwise calls Groq, parses the JSON response, and validates:
    - If confidence < 0.65 and decision != HOLD → override to HOLD
    - If JSON parsing fails → default to HOLD (fail-safe)

    Args:
        state: AgentState with market data and risk evaluation populated.

    Returns:
        Updated AgentState with decision, decision_confidence,
        decision_reasoning, and decision_summary populated.
    """
    logger.info("DecisionMaker starting — risk_score=%.2f", state["risk_score"])

    # ── Fast path: skip LLM when trading is blocked ──────────────────────────
    if state.get("circuit_breaker_active", False):
        return _set_hold(state, "Circuit breaker is active — all trading halted")

    if state.get("risk_score", 1.0) > 0.7:
        return _set_hold(
            state,
            f"Risk score {state['risk_score']:.2f} exceeds 0.7 hard limit — holding"
        )

    # ── Build LLM prompt ─────────────────────────────────────────────────────
    try:
        snapshot_context = _build_market_context(state)
        user_prompt = build_decision_prompt(state, snapshot_context)

        groq_client = GroqClient()
        raw_response = groq_client.complete(
            system_prompt=DECISION_SYSTEM_PROMPT,
            user_prompt=user_prompt,
        )

        decision_data = _parse_decision(raw_response)

    except Exception as exc:
        error_entry = {
            "node": "decision_maker",
            "error": str(exc),
            "time": datetime.now(timezone.utc).isoformat(),
        }
        state["errors"] = state.get("errors", []) + [error_entry]
        logger.error("DecisionMaker LLM call failed: %s", exc, exc_info=True)
        return _set_hold(state, f"LLM call failed: {exc}")

    # ── Validate and apply decision ───────────────────────────────────────────
    decision = decision_data.get("decision", "HOLD").upper()
    confidence = float(decision_data.get("confidence", 0.0))
    reasoning = decision_data.get("reasoning", "No reasoning provided")
    summary = decision_data.get("summary", decision)

    # Normalize decision value
    if decision not in ("BUY", "SELL", "HOLD"):
        logger.warning("LLM returned invalid decision '%s' — defaulting to HOLD", decision)
        decision = "HOLD"

    # Enforce confidence threshold: never BUY/SELL below 65% confidence
    if decision != "HOLD" and confidence < 0.65:
        logger.info(
            "DecisionMaker: overriding %s→HOLD (confidence %.2f < 0.65)",
            decision,
            confidence,
        )
        reasoning = f"Overridden to HOLD: confidence {confidence:.2f} below 0.65 threshold. Original reasoning: {reasoning}"
        decision = "HOLD"

    state["decision"] = decision
    state["decision_confidence"] = round(confidence, 3)
    state["decision_reasoning"] = reasoning
    state["decision_summary"] = summary

    logger.info(
        "DecisionMaker complete — %s (confidence=%.2f)",
        decision,
        confidence,
    )
    return state


def _set_hold(state: AgentState, reason: str) -> AgentState:
    """
    Set state to HOLD with 100% confidence and a given reason, skipping LLM.

    Args:
        state: Current AgentState.
        reason: Human-readable explanation for the HOLD override.

    Returns:
        Updated AgentState with HOLD decision.
    """
    state["decision"] = "HOLD"
    state["decision_confidence"] = 1.0
    state["decision_reasoning"] = reason
    state["decision_summary"] = "HOLD — " + reason
    logger.info("DecisionMaker fast-path HOLD: %s", reason)
    return state


def _build_market_context(state: AgentState) -> str:
    """
    Reconstruct a MarketSnapshot-style context string from AgentState fields.

    Args:
        state: AgentState populated by SignalCollector.

    Returns:
        Formatted multi-line string describing current market conditions.
    """
    change_sign = "+" if state["eth_price_change_1h"] >= 0 else ""
    headlines = state.get("news_headlines", [])
    headlines_block = "\n".join(f'  - "{h}"' for h in headlines) if headlines else "  - No headlines available"
    sentiment_display = state["sentiment_label"].replace("_", " ").title()

    return (
        f"MARKET SNAPSHOT — {state['timestamp']}\n"
        f"{'=' * 42}\n"
        f"ETH Price:        ${state['eth_price_usd']:,.2f} "
        f"({change_sign}{state['eth_price_change_1h']:.2f}% last hour)\n"
        f"Pool Liquidity:   ${state['pool_liquidity_usd']:,.0f} USD\n"
        f"24h Volume:       ${state['volume_24h_usd']:,.0f} USD\n"
        f"Fear/Greed Index: {state['fear_greed_index']}/100 ({sentiment_display})\n"
        f"\nRecent Headlines:\n{headlines_block}"
    )


def _parse_decision(raw_response: str) -> dict:
    """
    Parse the LLM response into a structured decision dictionary.

    Handles common LLM formatting quirks:
    - JSON wrapped in markdown code fences (```json ... ```)
    - Extra explanation text before or after the JSON block
    - Missing fields (defaults to HOLD on missing decision)

    Args:
        raw_response: Raw text returned by the LLM.

    Returns:
        Dictionary with keys: decision, confidence, reasoning, summary.

    Raises:
        ValueError: If no valid JSON object can be extracted.
    """
    text = raw_response.strip()

    # Strip markdown code fences: ```json ... ``` or ``` ... ```
    fence_pattern = r"```(?:json)?\s*([\s\S]*?)```"
    fence_match = re.search(fence_pattern, text)
    if fence_match:
        text = fence_match.group(1).strip()

    # Try to extract a JSON object from the text
    json_pattern = r"\{[\s\S]*\}"
    json_match = re.search(json_pattern, text)
    if not json_match:
        raise ValueError(f"No JSON object found in LLM response: {raw_response[:200]}")

    try:
        parsed = json.loads(json_match.group())
    except json.JSONDecodeError as exc:
        raise ValueError(f"JSON parse failed: {exc} — raw: {json_match.group()[:200]}")

    # Validate required fields and apply defaults
    return {
        "decision": str(parsed.get("decision", "HOLD")).upper(),
        "confidence": float(parsed.get("confidence", 0.5)),
        "reasoning": str(parsed.get("reasoning", "No reasoning provided")),
        "summary": str(parsed.get("summary", "Decision made by AI agent")),
    }
