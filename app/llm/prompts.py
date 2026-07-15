"""
LLM prompt templates for the autonomous DeFi agent decision maker.

The system prompt defines the agent's identity, constraints, and exact JSON
output format. The user prompt injects current market data and risk context.

Critical: the system prompt says the agent CANNOT trade above risk limits.
This is belt-and-suspenders with the code-level risk engine — prompts alone
are not sufficient for safety, but they reduce unnecessary HOLD overrides.
"""

from app.config import get_settings
from app.state.agent_state import AgentState

settings = get_settings()

DECISION_SYSTEM_PROMPT = """You are an autonomous DeFi trading agent operating on Ethereum Sepolia testnet.
Your role is to analyze market signals and make a single, well-reasoned trading decision.

You MUST respond with ONLY valid JSON in this exact format — no other text, no markdown, no explanation outside the JSON:
{
  "decision": "BUY" or "SELL" or "HOLD",
  "confidence": 0.0 to 1.0,
  "reasoning": "2-3 sentences explaining your analysis and why you chose this action",
  "summary": "One short sentence: action and primary reason"
}

Trading rules you must follow:
1. Only output BUY or SELL if confidence >= 0.65. Otherwise output HOLD.
2. If risk_score > 0.7, output HOLD regardless of market signals.
3. HOLD is always the correct answer when uncertain. Never guess.
4. Base your decision on: price trend direction, sentiment zone, liquidity depth, and risk flags.
5. Do not recommend trades that would violate the position size or risk limits provided.
6. BUY means: you believe ETH price will rise — buy WETH with USDC.
7. SELL means: you believe ETH price will fall — sell WETH for USDC.

Remember: this is testnet only. All trades are with test ETH. The analysis methodology
mirrors production systems but no real funds are at risk."""


def build_decision_prompt(state: AgentState, market_context: str) -> str:
    """
    Build the user-turn prompt by combining market context and risk evaluation.

    Injects the current market snapshot alongside the risk engine's output
    so the LLM reasons within the bounds the risk system has already set.

    Args:
        state: AgentState with market data and risk evaluation populated.
        market_context: Pre-formatted market snapshot string.

    Returns:
        Complete user prompt string for the LLM.
    """
    risk_summary = _format_risk_summary(state)

    return f"""{market_context}

RISK EVALUATION (run before your analysis):
{risk_summary}

Based on the above signals, provide your trading decision for the WETH/USDC pair.
Consider: price momentum, sentiment level, liquidity conditions, and risk constraints.
You must output only the JSON decision object — no other text."""


def _format_risk_summary(state: AgentState) -> str:
    """
    Format the risk evaluation section of the user prompt.

    Args:
        state: AgentState with risk fields populated by RiskEvaluator.

    Returns:
        Multi-line string summarizing current risk state.
    """
    flags_str = ", ".join(state.get("risk_flags", [])) or "None"
    risk_label = _risk_label(state.get("risk_score", 0.0))
    cb_status = "ACTIVE — all trading halted" if state.get("circuit_breaker_active") else "Inactive"

    return (
        f"Risk Score:        {state.get('risk_score', 0.0):.2f} / 1.0 ({risk_label})\n"
        f"Risk Flags:        {flags_str}\n"
        f"Circuit Breaker:   {cb_status}\n"
        f"Max Position Size: {state.get('position_size_eth', 0.0):.6f} ETH\n"
        f"Max Slippage:      {settings.max_slippage_percent}%\n"
        f"\nConstraints: Do not recommend BUY or SELL if risk_score > 0.7 or circuit breaker is active."
    )


def _risk_label(risk_score: float) -> str:
    """
    Convert a numeric risk score to a human-readable category.

    Args:
        risk_score: Float between 0.0 and 1.0.

    Returns:
        Risk category string: LOW, MODERATE, HIGH, or CRITICAL.
    """
    if risk_score < 0.3:
        return "LOW"
    elif risk_score < 0.5:
        return "MODERATE"
    elif risk_score < 0.7:
        return "HIGH"
    else:
        return "CRITICAL"
