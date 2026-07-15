"""
LangGraph StateGraph definition for the autonomous DeFi agent.

Builds and compiles the four-node pipeline:
    SignalCollector → RiskEvaluator → DecisionMaker → Executor

Conditional edges provide the safety gates:
- After SignalCollector: abort if total data failure
- After DecisionMaker: skip execution path for HOLD / high-risk decisions
"""

import logging

from langgraph.graph import END, StateGraph

from app.agent.conditions import check_signal_collection, should_execute
from app.agent.nodes.decision_maker import decision_maker_node
from app.agent.nodes.executor import executor_node
from app.agent.nodes.risk_evaluator import risk_evaluator_node
from app.agent.nodes.signal_collector import signal_collector_node
from app.state.agent_state import AgentState

logger = logging.getLogger(__name__)


def build_agent_graph():
    """
    Construct and compile the LangGraph StateGraph for one agent cycle.

    Node order rationale:
    1. SignalCollector  — must run first; all downstream nodes need real data
    2. RiskEvaluator    — pure-Python rules run before LLM to bound its options
    3. DecisionMaker    — LLM reasoning within the risk boundaries
    4. Executor         — blockchain calls last; only reached if decision is live

    Returns:
        Compiled LangGraph graph ready for .invoke(initial_state).
    """
    graph = StateGraph(AgentState)

    # Register all four nodes
    graph.add_node("signal_collector", signal_collector_node)
    graph.add_node("risk_evaluator", risk_evaluator_node)
    graph.add_node("decision_maker", decision_maker_node)
    graph.add_node("executor", executor_node)

    # Entry point
    graph.set_entry_point("signal_collector")

    # Signal collector → conditional: continue to risk OR abort on total failure
    graph.add_conditional_edges(
        "signal_collector",
        check_signal_collection,
        {
            "continue": "risk_evaluator",
            "failed": END,
        },
    )

    # Risk evaluator always feeds the decision maker
    graph.add_edge("risk_evaluator", "decision_maker")

    # Decision maker → conditional: executor handles both execute and skip paths
    # Routing to executor for both cases because executor logs the skip reason
    # and saves the decision record regardless of whether a trade was placed.
    graph.add_conditional_edges(
        "decision_maker",
        should_execute,
        {
            "execute": "executor",
            "skip_execution": "executor",
        },
    )

    # Executor is always terminal
    graph.add_edge("executor", END)

    compiled = graph.compile()
    logger.debug("Agent graph compiled successfully")
    return compiled
