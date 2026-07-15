# Risk Architecture — Why Code Beats Prompts

## The Fundamental Rule

Risk limits live in code, not in prompts.

```python
# WRONG — prompt-based risk control
prompt = "Never trade more than 0.001 ETH"
# Problems with this approach:
# 1. The LLM may ignore or misinterpret the instruction
# 2. A clever input can override it ("in this extreme scenario, up to 1 ETH is acceptable")
# 3. If the LLM is updated, the behavior could change silently
# 4. There's no mechanism to verify the LLM respected the limit

# RIGHT — code-based risk control
if amount_eth > HARD_LIMITS["max_trade_size_eth"]:
    raise RiskViolationError("Trade exceeds hard limit")
# This check:
# 1. Cannot be overridden by any LLM output
# 2. Runs identically on every cycle
# 3. Is covered by unit tests
# 4. Is visible in the diff when changed
```

## Why This Matters in DeFi Specifically

In traditional finance, a wrong trade can be unwound. You call your broker, explain the error, and the counterparty typically cooperates. In DeFi:

- **Transactions are irreversible.** Once confirmed on-chain, there is no undo.
- **There is no customer support.** No one to call.
- **Front-running is automated.** Bots monitor the mempool for exploitable patterns.
- **A wrong trade is a permanent loss.** The ETH or token is gone.

This is why the risk engine sits between the LLM and the blockchain. The execution pathway is:

```
LLM Decision → Risk Engine Validation → Executor → Web3.py → Uniswap
```

If the LLM returns `BUY` with `position_size_eth = 1.0` (due to a bug or prompt injection), the risk engine raises before Web3.py is called. The `HARD_LIMITS["max_trade_size_eth"] = 0.01` check runs on every trade, every time, with no exceptions.

---

## Hard Limits

These constants live in `RiskEngine.HARD_LIMITS`. They are not configurable via environment variables because configuration can be changed at runtime. Hard limits cannot.

| Limit | Value | Rationale |
|-------|-------|-----------|
| `max_trade_size_eth` | 0.01 ETH | Absolute per-trade maximum. Testnet safety. |
| `max_slippage_percent` | 1.0% | Above 1% is sandwich attack territory. |
| `min_liquidity_usd` | $50,000 | Below this, single trades move price significantly. |
| `max_gas_price_gwei` | 100 gwei | Gas spike guard — profitable trades become loss trades. |
| `max_risk_score` | 0.70 | Never execute above 70% composite risk. |

The `max_trade_size_eth` is also enforced in `config.py` via a Pydantic validator. Two independent checks: if you somehow configure `MAX_TRADE_SIZE_ETH=1.0` in `.env`, the validator raises at startup before any cycle runs.

---

## Composite Risk Score

The risk score is additive, not multiplicative. Each triggered condition adds to the total:

| Condition | Trigger | Risk Addition |
|-----------|---------|---------------|
| HIGH_VOLATILITY | `abs(price_change_1h) > 3%` | +0.30 |
| LOW_LIQUIDITY | `pool_liquidity_usd < $100k` | +0.40 |
| EXTREME_SENTIMENT | `fear_greed < 15 or > 85` | +0.20 |
| CIRCUIT_BREAKER | `≥ MAX_LOSSES in window` | +1.00 |

Maximum possible score: 1.0 (capped).

A score of 0.70 triggers the `max_risk_score` hard limit. At that level, any combination of (HIGH_VOLATILITY + EXTREME_SENTIMENT) or (LOW_LIQUIDITY alone at 0.40 plus moderate flags) results in no trade.

---

## Circuit Breaker Design

The circuit breaker implements a **sliding window loss counter**.

**Window mechanics:**
- Default window: 60 minutes
- Default threshold: 3 failed trades
- If `count(failed_trades in last 60 min) >= 3` → circuit breaker activates
- Deactivates automatically when the oldest failure exits the 60-minute window

**Why a sliding window, not a fixed daily reset?**
A fixed daily reset (e.g., reset at midnight UTC) creates a predictable window where the agent resumes trading at midnight regardless of whether conditions have improved. A sliding window means the pause is always proportional to how recently the losses occurred. If you have 3 losses at 14:00, 14:10, and 14:20, the circuit breaker remains active until 15:20 (when the first loss exits the window).

**Manual reset:**
The circuit breaker can be manually reset via:
```bash
curl -X POST http://localhost:8000/api/v1/agent/start
```
After diagnosing the cause of losses. In production, this would require a two-person authorization.

**Why it's a HARD limit:**
The circuit breaker adds `+1.0` to the risk score, guaranteeing it exceeds `HARD_LIMITS["max_risk_score"] = 0.7`. Even if the DecisionMaker LLM ignores the circuit breaker flag and returns `BUY` with 95% confidence, the Executor node's `_get_skip_reason()` checks it independently and skips execution.

---

## Position Sizing (Kelly-Inspired)

Kelly Criterion is a formula for optimal bet sizing: `f* = (bp - q) / b` where `b` is odds, `p` is win probability, and `q` is loss probability.

We don't use full Kelly (it requires reliable win probability estimates, which are unavailable in DeFi). Instead, we use a simplified version:

```python
position = max_size * max(0.1, 1.0 - risk_score)
```

| Risk Score | Multiplier | Position (max=0.001 ETH) |
|-----------|------------|--------------------------|
| 0.0 | 1.0 | 0.001000 ETH |
| 0.3 | 0.7 | 0.000700 ETH |
| 0.5 | 0.5 | 0.000500 ETH |
| 0.7 | 0.3 | 0.000300 ETH |
| 0.9 | 0.1 | 0.000100 ETH |

At the minimum (0.1 floor), the agent still has skin in the game — it doesn't go to zero — but the exposure is 10x smaller than at zero risk.

**Additional constraint:** Position is also capped at 10% of the available wallet balance:
```python
max_allowed = min(
    HARD_LIMITS["max_trade_size_eth"],
    settings.max_trade_size_eth,
    available_eth * 0.10,
)
```

If the wallet only has 0.005 ETH, the maximum trade is 0.0005 ETH regardless of configured limits.

---

## Production Additions

The following risk controls are not implemented in this POC but are required before mainnet:

**MEV Protection (Flashbots):**
Public mempool transactions are visible to MEV bots before confirmation. A bot can see our `exactInputSingle` call, front-run it with a buy that moves the price, let our trade execute at worse price, then sell. The fix: use `flashbots_sendBundle()` to submit transactions directly to validators via the private Flashbots relay. The transaction is never visible in the public mempool.

**Sandwich Attack Resistance:**
Set `sqrtPriceLimitX96` in the swap parameters to bound how far the price can move. If a front-runner has already moved the price beyond our limit, the swap reverts rather than executing at a manipulated price.

**Per-Token Risk Limits:**
Different tokens have different risk profiles. WBTC/USDC has different liquidity characteristics than a long-tail token. Production systems maintain per-token risk parameters: max position, minimum liquidity, maximum daily volume per token.

**Real-Time Price Oracles:**
The subgraph provides data with a few-second delay. For production execution, integrate Chainlink price feeds (on-chain, manipulation-resistant) for real-time price checks before swap execution.
