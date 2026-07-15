# Agent Decision Flow — Step-by-Step

## Overview

One agent cycle consists of four sequential nodes. Each node transforms the `AgentState`. Here is a complete walkthrough of what happens during a typical cycle.

---

## Cycle Initialization

Before the LangGraph is invoked, `main.py` creates the initial state:

```python
initial_state = AgentState(
    cycle_id="a3f7b2c1-...",    # UUID4, unique to this cycle
    timestamp="2025-01-15T14:23:01+00:00",
    cycle_number=47,
    eth_price_usd=0.0,           # Will be populated by SignalCollector
    # ... all other fields at safe defaults
    decision="HOLD",             # Default until DecisionMaker runs
    status="running",
)
```

---

## Node 1: SignalCollector

**What it does:**
Calls `MarketSnapshotAggregator.aggregate()` which fires three concurrent data fetches:
1. `PriceFeed.get_eth_price()` — queries Uniswap V3 subgraph
2. `LiquidityMonitor.get_pool_stats()` — queries pool contract slot0()
3. `SentimentFeed.get_sentiment()` — generates time-based fear/greed index

**State after Node 1:**
```
eth_price_usd:       2847.32
eth_price_change_1h: +1.24%
pool_liquidity_usd:  4230000.0
volume_24h_usd:      890000.0
fear_greed_index:    42
sentiment_label:     "fear"
news_headlines:      ["SEC delays ETF...", "Gas fees low...", "DeFi TVL..."]
```

**Conditional edge:**
If `eth_price_usd == 0.0 AND len(errors) > 0` → route to END (abort cycle)
Otherwise → continue to RiskEvaluator

---

## Node 2: RiskEvaluator

**What it does:**
Runs five pure-Python checks in sequence:

```
Check 1: abs(1.24%) = 1.24% < 3.0% → No HIGH_VOLATILITY flag
Check 2: $4,230,000 > $100,000 → No LOW_LIQUIDITY flag  
Check 3: fear_greed=42 (not < 15 or > 85) → No EXTREME_SENTIMENT flag
Check 4: DB query → 0 recent losses → No CIRCUIT_BREAKER flag
Check 5: Composite risk = 0.00
Position: 0.001 * max(0.1, 1-0.0) = 0.001 ETH
```

**State after Node 2:**
```
risk_score:          0.0
risk_flags:          []
circuit_breaker_active: false
position_size_eth:   0.001
```

**Example with flags triggered:**
If price change was +5.0% and liquidity was $45,000:
```
HIGH_VOLATILITY: +0.30
LOW_LIQUIDITY:   +0.40
Total risk:       0.70  (just at the limit)
Position:         0.001 * max(0.1, 1-0.70) = 0.0003 ETH
```

---

## Node 3: DecisionMaker

**What it does:**
1. Checks circuit_breaker_active (False) — proceed
2. Checks risk_score (0.0 ≤ 0.7) — proceed to LLM
3. Builds prompt with market context + risk evaluation
4. Calls Groq API (LLaMA 3 70B)
5. Parses JSON response
6. Validates confidence >= 0.65

**LLM Input Prompt (excerpt):**
```
MARKET SNAPSHOT — 2025-01-15T14:23:01
==========================================
ETH Price:        $2,847.32 (+1.24% last hour)
Pool Liquidity:   $4,230,000 USD
24h Volume:       $890,000 USD
Fear/Greed Index: 42/100 (Fear)

Recent Headlines:
  - "SEC delays ETF decision for third time"
  - "Ethereum gas fees hit 6-month low"
  - "DeFi TVL recovers to $80B"

RISK EVALUATION:
Risk Score:        0.00 / 1.0 (LOW)
Risk Flags:        None
Circuit Breaker:   Inactive
Max Position Size: 0.001000 ETH
```

**LLM Output:**
```json
{
  "decision": "HOLD",
  "confidence": 0.71,
  "reasoning": "Fear sentiment (42/100) warrants caution despite positive price momentum. The SEC news creates regulatory uncertainty. With low risk flags, a HOLD preserves optionality without commitment.",
  "summary": "HOLD — fear sentiment offsets positive price momentum"
}
```

**Validation:**
- decision = "HOLD" ✓
- confidence = 0.71 (≥ 0.65) ✓
- No override needed

**State after Node 3:**
```
decision:            "HOLD"
decision_confidence: 0.71
decision_reasoning:  "Fear sentiment (42/100) warrants caution..."
decision_summary:    "HOLD — fear sentiment offsets positive price momentum"
```

**Conditional edge:**
`should_execute()` returns "skip_execution" because `decision == "HOLD"`
→ route to Executor (executor handles the skip log and DB save)

---

## Node 4: Executor

**What it does:**
1. `_get_skip_reason()` → returns "Agent decided HOLD"
2. Sets `trade_executed = False`, `tx_status = "skipped"`
3. Calls `_save_to_database()` to persist the full cycle record
4. Sets `status = "completed"`

**State after Node 4:**
```
trade_executed:    false
tx_hash:           ""
tx_status:         "skipped"
execution_reason:  "Agent decided HOLD"
status:            "completed"
```

---

## BUY Execution Example

When conditions favor a buy (high confidence, low risk, bullish signals):

```
DecisionMaker output: BUY, confidence=0.85
should_execute() → "execute"
Executor._get_skip_reason() → "" (no reason to skip)

Step 1: GasEstimator.estimate_trade_cost_eth()
  → 180,000 gas × 3.5 gwei = 0.00063 ETH
  
Step 2: is_trade_profitable(0.001, 0.00063)
  → 0.001 / 0.00063 = 1.59x < 10x
  → FAIL: too small relative to gas
  → Execution skipped: "Trade unprofitable"
```

In this example, the trade is rejected not by risk (risk_score was fine) but by gas economics. This is an important distinction: a trade can be directionally correct but economically wrong due to gas.

If gas was lower (e.g. 1 gwei):
```
Step 2: is_trade_profitable(0.001, 0.00018)
  → 0.001 / 0.00018 = 5.6x < 10x → still fails
```

This illustrates why `max_trade_size_eth = 0.001` is at the edge of profitability on Sepolia. In production, minimum trade sizes are typically 0.1-1.0 ETH where gas is negligible relative to trade value.

---

## Dashboard Output

At cycle completion, the terminal shows:

```
─── CYCLE #47  2025-01-15T14:23:01+00:00

╭─ MARKET SIGNALS ──────────────────────────────────╮
│ ETH Price:    $2,847.32  (+1.24% 1h)               │
│ Liquidity:    $4,230,000 USD                        │
│ 24h Volume:   $890,000 USD                         │
│ Fear/Greed:   42/100  Fear                         │
╰────────────────────────────────────────────────────╯

╭─ RISK EVALUATION ─────────────────────────────────╮
│ Risk Score:       0.00  [LOW]                      │
│ Flags:            None                             │
│ Circuit Breaker:  Inactive                         │
│ Position Size:    0.001000 ETH                     │
╰────────────────────────────────────────────────────╯

╭─ DECISION ────────────────────────────────────────╮
│ Action:     HOLD  confidence: 0.71  [███████░░░]  │
│ Summary:    HOLD — fear sentiment offsets momentum │
╰────────────────────────────────────────────────────╯

╭─ EXECUTION ───────────────────────────────────────╮
│ Status:  SKIPPED                                   │
│ Detail:  Agent decided HOLD                        │
╰────────────────────────────────────────────────────╯

  ─── Cycle complete in 3,241ms ───
```
