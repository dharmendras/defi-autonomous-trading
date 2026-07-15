# Lessons Learned — Production War Stories

These lessons come from operating automated trading systems with real funds. Each one corresponds to a production incident or near-miss. The code in this POC was written with these lessons already applied.

---

## Lesson 1: LLMs Produce Inconsistent JSON

**What happened:**
In the early version of the DecisionMaker, the LLM was prompted to "respond with JSON." It did — most of the time. But about 30% of cycles, the LLM returned the JSON wrapped in markdown code fences (` ```json ... ``` `). Another 15% of the time, it added a sentence of explanation before the JSON block: *"Based on the market conditions, here is my decision:"* followed by the JSON. Occasionally it returned valid JSON with extra fields we didn't expect (`"confidence_reasoning"`, `"alternative_decision"`) that caused our strict parser to throw.

**What broke:**
The cycle crashed at the parsing step. `json.loads()` on ` ```json\n{"decision": ...}\n``` ` raises `JSONDecodeError`. The agent loop halted. We missed three cycles before the on-call engineer noticed.

**The fix, now in this codebase:**
`_parse_decision()` in `decision_maker.py` strips markdown fences, extracts the first JSON object it finds using a regex, and applies field defaults for any missing keys. If the entire parsing process fails, it defaults to `HOLD` and logs the error to state. The agent never crashes on bad LLM output.

```python
# Strip markdown fences first
fence_pattern = r"```(?:json)?\s*([\s\S]*?)```"
fence_match = re.search(fence_pattern, text)
if fence_match:
    text = fence_match.group(1).strip()

# Then extract the JSON object
json_pattern = r"\{[\s\S]*\}"
json_match = re.search(json_pattern, text)
```

**The deeper lesson:** Never trust raw LLM output as structured data in a production system. Always parse defensively. Always have a fallback. For safety-critical decisions, the fallback should be the most conservative option (HOLD, in our case).

---

## Lesson 2: Gas Price Spikes Kill Trade Profitability

**What happened:**
During a period of network congestion in 2024, Ethereum gas prices spiked from ~8 gwei to ~180 gwei in under 10 minutes. Our agent had a pending trade decision and executed it. The trade size was 0.01 ETH. The gas cost at 180 gwei was approximately 0.032 ETH — 3x the trade size. We paid more in gas than the value we were trading.

**What broke:**
The trade executed "successfully" in the sense that the transaction confirmed. But we lost 0.032 ETH in gas to move 0.01 ETH in value. Net loss: -0.022 ETH on a trade that was supposed to generate profit.

**The fix, now in this codebase:**
`GasEstimator.is_trade_profitable()` checks that `trade_size > gas_cost * 10` before any swap is executed. If the 10x ratio is not met, the trade is rejected with reason "Trade unprofitable: gas cost too high." This check runs on every execution attempt.

```python
def is_trade_profitable(self, trade_size_eth: float, gas_cost_eth: float) -> bool:
    ratio = trade_size_eth / gas_cost_eth
    return ratio >= 10.0  # Minimum 10x coverage
```

The `GasEstimator` also adds a 10% buffer above current gas price (`recommended = base * 1.10`) to account for price movement between estimation and submission.

**The deeper lesson:** Gas profitability is not optional — it's part of the trade logic. Any system that can execute during network congestion must check gas costs before submission, not after.

---

## Lesson 3: The Agent Loop and the API Share State

**What happened:**
APScheduler runs agent cycles in a background thread pool. FastAPI routes run in the main asyncio event loop. Both components wrote to the SQLite database. When a cycle happened to complete at the same moment someone hit a `/decisions` API endpoint, we got:

```
sqlalchemy.exc.OperationalError: (sqlite3.OperationalError) database is locked
```

This happened about 1-2% of the time in testing. On a high-traffic API with frequent agent cycles, it would happen constantly.

**What broke:**
The API endpoint returned 500. The failing database write from the agent cycle meant the decision was lost — not recorded. The agent loop continued but the record was missing.

**The fix, now in this codebase:**
All database operations go through `DecisionRepository`, which creates a new `AsyncSession` per operation from a shared async engine. SQLAlchemy's async engine serializes writes through the asyncio event loop — two async coroutines cannot both be inside a transaction simultaneously. The key constraint: **never share a raw database connection or session across threads or coroutines**.

The `executor_node` and the API routes never touch the database directly — they always go through the repository class. This is enforced by convention and code structure, not by a lock.

**The deeper lesson:** In concurrent systems, shared mutable state (including databases) requires serialization. SQLite's file-level locking is too coarse for concurrent writes. The fix is not to use a "better" SQLite configuration — it's to ensure only one writer at a time through the async event loop. For production, move to PostgreSQL which handles concurrent writes at the row level.

---

## Lesson 4: Testnet RPC Endpoints Are Unreliable

**What happened:**
Free Alchemy testnet endpoints have rate limits and occasional service interruptions. During development, we observed:
- Endpoints returning stale data (blocks from 30+ seconds ago)
- Requests timing out after 30 seconds
- Sporadic 429 rate limit responses
- Occasional 500 errors from Alchemy infrastructure

Our first implementation used `web3.eth.get_block_number()` to verify connectivity. When Alchemy returned a stale response (not a timeout), this check passed but subsequent calls would fail with unexpected data.

**What broke:**
The agent logged "RPC connected" and then crashed when the next call returned stale or empty data. The crash propagated up and killed the entire cycle. Since APScheduler caught the exception, the next cycle started fine — but we had a 60-second gap with no monitoring of what happened.

**The fix, now in this codebase:**
All blockchain calls are wrapped in try/except at both the Web3Client level and in the consuming node. The Web3Client retries failed connections 3 times with exponential backoff before raising. The SignalCollector, LiquidityMonitor, and UniswapClient each have their own fallback to mock values on any exception.

The agent never crashes on RPC failure. Instead, it logs the error to `state["errors"]`, falls back to mock data, and completes the cycle with a HOLD decision.

```python
# Every blockchain call follows this pattern:
try:
    return self._fetch_from_chain()
except Exception as exc:
    logger.warning("RPC call failed (%s), using mock values", exc)
    return self._mock_pool_stats()
```

**The deeper lesson:** External dependencies fail. Design for failure, not for success. The "happy path" where everything works is not the only path you test. In production, I measure RPC failure rate and alert when it exceeds 5% — that's a signal to switch providers, not just retry.

---

## Lesson 5: The Circuit Breaker Saved Us in Testing

**What happened:**
During integration testing of an early version of the DecisionMaker, a bug in the prompt caused the LLM to interpret every market condition as a `BUY` signal. The LLM was returning `BUY` with 0.90+ confidence on every call because the prompt accidentally included "BUY" in the examples section with no counterexamples.

In 10 minutes of testing at 60-second intervals, the agent attempted 10 consecutive BUY trades.

**What was at risk:**
On testnet, this was annoying but harmless. If this bug had made it to mainnet, 10 BUY trades at 0.001 ETH each = 0.01 ETH lost in gas alone, plus potential price impact from one-sided pressure.

**What actually happened:**
After the 3rd failed trade (the test wallet didn't have enough USDC for the swap), the circuit breaker activated. The remaining 7 cycles completed with `circuit_breaker_active = True` and `trade_executed = False`. The incident was contained.

**Why this matters:**
The circuit breaker is a HARD limit, not a configuration option. It cannot be disabled via API. The only way to reset it is to wait out the 60-minute window. This is intentional. If a bug causes repeated bad trades, the right response is to stop trading, not to reset the circuit breaker immediately. The engineer on call needs to diagnose the root cause before resuming.

**The lesson recorded in code:**
In `risk_evaluator_node`, the circuit breaker check adds `+1.0` to the risk score — not just a flag. This ensures `risk_score > HARD_LIMITS["max_risk_score"]` is always true when the breaker is active, blocking execution even if the Executor node's own circuit breaker check somehow fails.

**The deeper lesson:** Circuit breakers are not pessimistic engineering — they are a sign of engineering maturity. Any automated system that can move money needs a rate limiter on errors. If your tests never trigger the circuit breaker, your tests aren't covering enough failure scenarios.

---

## Summary: The Meta-Lesson

Every one of these incidents has the same root cause: **assuming the happy path is the only path**.

- LLM produces consistent JSON → It doesn't, sometimes.
- Gas prices are stable → They aren't, during events.
- One writer at a time → Not true with concurrent threads.
- RPC endpoints are reliable → Not on free tiers.
- The agent won't enter a bad loop → It will, if there's a bug.

Production DeFi engineering is not about building systems that work when everything is fine. It's about building systems that fail gracefully when anything goes wrong, and that stop themselves before the damage becomes severe.

This is why the circuit breaker exists. This is why every external call has a fallback. This is why risk limits are in code, not in prompts.
