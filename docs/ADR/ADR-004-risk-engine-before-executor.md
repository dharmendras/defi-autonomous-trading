# ADR-004: Risk Engine Runs Before the Executor — Always

**Status:** Accepted  
**Date:** 2025-01-15  
**Deciders:** Dharmendra Singh Baghel

---

## Context

The system has four nodes: SignalCollector, RiskEvaluator, DecisionMaker, Executor. The question was: what is the relationship between the LLM's decision and the risk engine's output?

Two philosophies:
1. **Risk as input to the LLM:** Give the LLM the risk data and let it decide whether to trade based on risk. The LLM is the single decision point.
2. **Risk as a hard gate before execution:** Run risk evaluation before the LLM. LLM reasoning happens within risk bounds. After the LLM, apply risk checks again as a safety net.

---

## Decision

**Risk engine is always Node 2. Executor is always Node 4. The LLM output is advice. The risk engine is law.**

The pipeline order is non-negotiable:
```
SignalCollector → RiskEvaluator → DecisionMaker → Executor
                  (code logic)    (LLM reasoning)  (blockchain)
```

---

## Rationale

**1. The LLM cannot be fully trusted.**

Large language models are probabilistic. They can:
- Misinterpret market signals (over-weight a single headline)
- Return inconsistent confidence scores across similar inputs
- Occasionally fail catastrophically (hallucinate very high confidence on a bad signal)

Risk limits in code are deterministic. They execute identically on every cycle.

**2. The LLM's output is already constrained by risk evaluation.**

When the LLM writes its reasoning, it has already been told: "Risk score is 0.82/1.0. Do not recommend BUY or SELL at this risk level." This is a soft constraint in the prompt. But the hard constraint is the `risk_evaluator_node` setting `risk_score = 0.82` in state, and the conditional edge checking `state["risk_score"] > 0.7` before routing to the executor.

The LLM could ignore the soft constraint in its prompt. It cannot ignore the hard constraint in the graph's routing logic.

**3. Some profitable trades will be blocked by risk limits. That is intentional.**

This is the hardest tradeoff to accept. If market conditions are bullish but risk score is 0.75 (just over the 0.70 limit), the agent will HOLD even if the LLM is 90% confident in a BUY. Some of those BUYs would have been profitable.

We accept missing profitable trades to guarantee we never execute dangerous trades. The asymmetry is intentional: the downside of a bad trade in DeFi (permanent loss) is far worse than the upside of a missed trade (opportunity cost).

---

## Consequences

**Accepted costs:**
- Some profitable opportunities are missed when risk score is just above the threshold
- The risk thresholds need calibration over time (0.7 is a starting point)

**Invariant maintained:**
No blockchain call is ever made when `risk_score > 0.7` or `circuit_breaker_active == True`. This invariant is enforced by both the conditional edge in `graph.py` and the skip check in `executor_node`. Two independent code paths enforce it.
