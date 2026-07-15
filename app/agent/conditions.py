"""
Conditional edge logic for the LangGraph agent state machine.

Each function here maps an AgentState to a routing key string that
LangGraph uses to select the next node. These are the "smart junctions"
in the pipeline — they keep branching logic out of the nodes themselves.
"""

from app.state.agent_state import AgentState


def check_signal_collection(state: AgentState) -> str:
    """
    Abort the cycle early if signal collection completely failed.

    A zero ETH price combined with errors is the fingerprint of total
    data source failure (network down, subgraph unreachable, etc.).
    In this case there is no point running risk evaluation or LLM reasoning.

    Args:
        state: AgentState after SignalCollector has run.

    Returns:
        "continue" if market data was collected (even partial), else "failed".
    """
    has_errors = len(state.get("errors", [])) > 0
    price_is_zero = state.get("eth_price_usd", 0.0) == 0.0

    if price_is_zero and has_errors:
        return "failed"
    return "continue"


def should_execute(state: AgentState) -> str:
    """
    Route to 'execute' only if the decision is actionable with acceptable risk.

    Even though the Executor node has its own skip checks, routing here
    avoids any chance of the executor trying to call blockchain APIs when
    we already know the trade will be skipped. It's a belt-and-suspenders
    design — the graph routes to executor for both paths, and the executor
    handles the internal distinction.

    Args:
        state: AgentState after DecisionMaker has run.

    Returns:
        "execute" if the decision may be actionable, "skip_execution" otherwise.
    """
    if state.get("circuit_breaker_active", False):
        return "skip_execution"

    if state.get("risk_score", 1.0) > 0.7:
        return "skip_execution"

    if state.get("decision", "HOLD") == "HOLD":
        return "skip_execution"

    return "execute"
