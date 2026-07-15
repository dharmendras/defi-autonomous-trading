# ADR-001: Use LangGraph for Agent Loop Orchestration

**Status:** Accepted  
**Date:** 2025-01-15  
**Deciders:** Dharmendra Singh Baghel

---

## Context

The agent needs to execute a multi-step pipeline on each cycle: collect signals, evaluate risk, make an LLM-based decision, and conditionally execute a trade. The pipeline has conditional branches (abort on signal failure, skip execution on HOLD) and shared state that flows through all steps.

Three implementation options were considered:

**Option A: APScheduler loop + if/else**
```python
def agent_cycle():
    signals = collect_signals()
    if signals is None:
        return
    risk = evaluate_risk(signals)
    decision = make_decision(signals, risk)
    if decision != "HOLD" and risk.score < 0.7:
        execute_trade(decision)
```
Simple. No dependencies. Works. But testing requires mocking the entire function; you can't test `evaluate_risk` in isolation without running the whole cycle.

**Option B: LangGraph StateGraph**
Each step is a node with typed inputs/outputs. Conditional branches are explicit edge functions. State is a typed dict that flows unchanged through all nodes.

**Option C: Custom state machine class**
Write a `class AgentStateMachine` with methods for each transition. More control than LangGraph, more code, no OSS backing.

---

## Decision

**LangGraph.**

---

## Rationale

**1. Independent testability.** Each node is `f(AgentState) → AgentState`. Test `risk_evaluator_node` by: build a state dict, call the function, assert. No APScheduler, no mock cycle, no patching of globals.

**2. Conditional edges are testable and explicit.** `check_signal_collection(state) -> str` and `should_execute(state) -> str` are pure functions. Unit test them with: `assert check_signal_collection({"eth_price_usd": 0, "errors": [...]}) == "failed"`. The routing logic is not buried in if/else inside a monolithic function.

**3. Adding human-in-the-loop requires one graph change:**
```python
# Add approval node
graph.add_node("human_approval", human_approval_node)
# Add edge from decision_maker to human_approval
graph.add_edge("decision_maker", "human_approval")  
# Add conditional from human_approval to executor
graph.add_conditional_edges("human_approval", approval_check, {...})
```
With Option A (if/else), this requires refactoring the monolithic `agent_cycle()` function.

**4. State is already a TypedDict.** LangGraph's requirement for a TypedDict state coincides with what we want for the database record — a complete snapshot of every field at every point in the cycle. The state that flows through LangGraph is the same dict we serialize to SQLite.

---

## Consequences

**Accepted costs:**
- `langgraph` dependency (~50KB), `langchain` dependency (~several MB) added to requirements
- LangGraph version 0.1.x API will change; plan to pin version and review on upgrade
- Slight overhead from LangGraph's internal state management vs. raw Python dict mutation

**Rejected alternatives' key weakness:**
- Option A (if/else): branching logic is embedded in a monolithic function, difficult to test branches independently
- Option C (custom state machine): equivalent capability but requires maintaining 500+ lines of state machine infrastructure
