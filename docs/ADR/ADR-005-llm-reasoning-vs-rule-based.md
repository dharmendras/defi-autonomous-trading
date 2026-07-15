# ADR-005: LLM Reasoning for Decisions, Rules for Hard Limits

**Status:** Accepted  
**Date:** 2025-01-15  
**Deciders:** Dharmendra Singh Baghel

---

## Context

Two approaches for the decision-making component:

**Option A: Pure rule-based system**
```python
if fear_greed < 30 and price_change_1h > 0 and liquidity > 2_000_000:
    return "BUY"
elif fear_greed > 75 and price_change_1h < -2:
    return "SELL"
else:
    return "HOLD"
```

**Option B: LLM reasoning for complex signals + rules for hard limits**
```python
# Rules for hard limits (executed in RiskEvaluator):
if risk_score > 0.7: return "HOLD"  # Code-enforced

# LLM for nuanced reasoning (executed in DecisionMaker):
response = llm.complete(market_context)  # Contextual interpretation
```

---

## Decision

**LLM for trade reasoning. Code for hard limits. They are complementary, not alternatives.**

---

## Rationale

**Rules cannot understand context.**

Consider: `RSI < 30 → BUY` (classic mean-reversion signal).

During a black swan event (exchange hack, regulatory ban), RSI may drop below 30 and continue dropping for days. A rule-based system executes the BUY. An LLM reading the news headline "Major exchange halts withdrawals — $500M at risk" understands this is not a mean-reversion opportunity; it's a directional move driven by a structural event.

Conversely, `RSI < 30` on a Tuesday morning with low volatility, positive news flow, and high liquidity might be a genuine buy signal the rule correctly identifies.

The RSI level is the same in both cases. The interpretation depends on context. Rules cannot interpret context. LLMs can.

**LLMs cannot be trusted for hard limits.**

The argument for rules: they are deterministic, testable, and cannot be manipulated by prompt injection. An LLM can be told "never trade more than 0.001 ETH" and still output a position_size recommendation of 0.01 ETH if the prompt is cleverly constructed.

This is why hard limits live in `RiskEngine.HARD_LIMITS` as Python constants, not in the LLM prompt. The LLM provides directional reasoning (BUY/SELL/HOLD with explanation). The risk engine provides immutable constraints.

**The combination outperforms either alone.**

| Scenario | Rule-only | LLM-only | Combined |
|----------|-----------|----------|----------|
| Normal market | ✓ | ✓ | ✓ |
| News event changes context | ✗ | ✓ | ✓ |
| Extreme market conditions | ✓ (hard limit) | ? (may ignore limit) | ✓ (code limit) |
| Gas price spike | ✗ (no rule) | ? | ✓ (GasEstimator) |
| Circuit breaker needed | ? | ? | ✓ (code) |

---

## Calibration Notes

The decision to trust LLM reasoning within risk bounds depends on:
- The quality of the LLM (LLaMA 3 70B is a capable model for structured reasoning)
- The quality of the prompt (system prompt specifies JSON format + decision rules explicitly)
- The presence of confidence thresholds (confidence < 0.65 → HOLD override)
- The fallback behavior (JSON parse failure → HOLD)

If the LLM reasoning quality degrades (e.g., due to model updates or prompt drift), the worst case is more HOLD decisions — not bad trades. The risk engine ensures bad LLM outputs produce no-ops, not losses.
