# Architecture — On-Chain AI Agent: Autonomous DeFi Executor

> This POC is based on two production systems I delivered: **Stretus** (multi-asset strategy automation platform with AI-driven signal processing and live execution) and **Trenches AI** (AI-powered token discovery and automated trading on Solana and EVM chains). In production, these systems processed thousands of signals per minute and executed autonomous trades with real funds. This POC demonstrates the core architecture pattern on Sepolia testnet.

---

## System Overview

The On-Chain AI Agent is an autonomous loop that runs every 60 seconds. Each cycle collects market signals, evaluates risk, reasons with an LLM, and conditionally executes a swap on Uniswap V3. Every decision — including HOLD decisions — is recorded to a SQLite database and exposed through a REST API.

The system is designed around one core principle: **the LLM is an advisor, not an executor**. The LLM produces structured JSON. Code validates it. The risk engine approves or rejects it. Only then does Web3.py touch the blockchain.

---

## Architecture Diagram

```
┌─────────────────────────────────────────────────────────────────┐
│                       ON-CHAIN AI AGENT                          │
│                                                                   │
│  ┌──────────────────┐    ┌──────────────────┐                   │
│  │  Price Feed       │    │  Liquidity        │                   │
│  │  (Uniswap V3      │    │  Monitor          │                   │
│  │   Subgraph)       │    │  (Pool Contract)  │                   │
│  └────────┬──────────┘    └────────┬──────────┘                   │
│           │                         │                              │
│           └───────────┬─────────────┘                             │
│                       ▼                                            │
│             ┌──────────────────────┐                              │
│             │   Sentiment Feed      │                              │
│             │   (Fear/Greed + News) │                              │
│             └──────────┬────────────┘                              │
│                        │                                           │
│    ┌───────────────────▼──────────────────────────────────────┐  │
│    │              LANGGRAPH STATE MACHINE                       │  │
│    │                                                             │  │
│    │  ┌─────────────────────────────────────────────────────┐  │  │
│    │  │  Node 1: SignalCollector                             │  │  │
│    │  │  Aggregates all feeds into AgentState                │  │  │
│    │  └──────────────────────┬──────────────────────────────┘  │  │
│    │                          │ conditional: abort if all fail   │  │
│    │  ┌───────────────────────▼──────────────────────────────┐  │  │
│    │  │  Node 2: RiskEvaluator                               │  │  │
│    │  │  Pure-Python rules → risk_score, flags, CB check     │  │  │
│    │  └──────────────────────┬──────────────────────────────┘  │  │
│    │                          │ always continues                 │  │
│    │  ┌───────────────────────▼──────────────────────────────┐  │  │
│    │  │  Node 3: DecisionMaker                               │  │  │
│    │  │  LLaMA 3 70B via Groq → BUY / SELL / HOLD           │  │  │
│    │  └──────────────────────┬──────────────────────────────┘  │  │
│    │                          │ conditional: skip if HOLD/risk  │  │
│    │  ┌───────────────────────▼──────────────────────────────┐  │  │
│    │  │  Node 4: Executor                                    │  │  │
│    │  │  Web3.py → Uniswap V3 SwapRouter (or skip)          │  │  │
│    │  └──────────────────────┬──────────────────────────────┘  │  │
│    └─────────────────────────┼────────────────────────────────┘  │
│                               │                                    │
│                ┌──────────────▼───────────────┐                   │
│                │    Uniswap V3 Sepolia          │                   │
│                │    SwapRouter Contract         │                   │
│                └───────────────────────────────┘                   │
│                                                                   │
│  ┌──────────────────────┐   ┌────────────────────────────────┐  │
│  │  SQLite DB             │   │  FastAPI REST API               │  │
│  │  (Decision Log)        │   │  /api/v1/decisions              │  │
│  │  agent_decisions.db    │   │  /api/v1/agent/status           │  │
│  └──────────────────────┘   │  /api/v1/market/snapshot         │  │
│                               └────────────────────────────────┘  │
│                                                                   │
│  ┌──────────────────────────────────────────────────────────────┐ │
│  │  APScheduler (60s interval) → agent_cycle() → LangGraph      │ │
│  └──────────────────────────────────────────────────────────────┘ │
└─────────────────────────────────────────────────────────────────┘
```

---

## Why LangGraph for the Agent Loop

The agent could have been implemented as a simple `while True:` loop with if/else branching. LangGraph adds four concrete benefits that justify the dependency:

**1. Explicit state transitions.** Every field touched by every node is defined in `AgentState`. There are no hidden side effects. You can read the TypedDict and understand the full lifecycle of one agent cycle.

**2. Conditional edges as safety gates.** `check_signal_collection` and `should_execute` are pure functions that map state to routing keys. Safety logic is in one place, not scattered across node implementations.

**3. Independent testability.** Each node is a standalone function: `f(AgentState) → AgentState`. You can test `risk_evaluator_node` by constructing an input state, calling the function, and asserting on the output. No mocking of graph infrastructure required.

**4. Easy extension.** Adding a human-in-the-loop approval step before execution is one `graph.add_node()` call and one `graph.add_conditional_edges()` call. No refactoring of existing nodes.

---

## The 4-Node Pipeline: Why This Order

The node order is not arbitrary. Each node's position is constrained by its data dependencies:

**Node 1: SignalCollector must run first.** All downstream nodes need real market data. If SignalCollector ran after RiskEvaluator, the risk evaluation would operate on zero-value defaults. The conditional edge after SignalCollector provides an early abort: if ALL feeds return zeros with errors, we skip the LLM call (which would be meaningless) and end the cycle.

**Node 2: RiskEvaluator before DecisionMaker.** Hard limits are checked in code before the LLM sees the data. This matters because the LLM prompt can state "if risk_score > 0.7 then HOLD" but a sufficiently crafted input could get the LLM to ignore that instruction. The code-level check cannot be bypassed by any input.

**Node 3: DecisionMaker before Executor.** The LLM produces a structured recommendation. It does not call contracts. This separation means LLM output is always a validated Python dict before any blockchain operation begins.

**Node 4: Executor is always last.** Only one node touches the blockchain. If we ever need to add audit logging, pre-execution simulation (eth_call), or human approval — they slot in before this node. The blockchain call is the final, irreversible step.

---

## Critical Design: LLM Cannot Directly Execute Trades

This is the most important architectural decision in the system.

The LLM calls a Groq API endpoint. It returns text. `_parse_decision()` extracts a JSON object. The JSON object is validated against expected fields and ranges. Only after validation does the Executor node read the decision and call `UniswapClient.execute_swap()`.

The LLM cannot:
- Call Web3.py directly
- Access the private key
- Set its own position size (position size is calculated by RiskEvaluator)
- Override the circuit breaker
- Bypass the 0.65 confidence minimum

This architecture is directly analogous to how human traders work at institutions: the analyst (LLM) produces a recommendation, compliance (risk engine) approves it, and operations (executor) places the order. The analyst cannot place orders directly.

---

## State as the Audit Trail

`AgentState` is a TypedDict with every field populated by every node. The final state is serialized to SQLite after each cycle. This means you can:

1. Query any historical cycle and see every market signal, risk flag, LLM reasoning, and execution outcome
2. Replay a cycle by reconstructing its input state from the database
3. Debug unexpected decisions by looking at what the LLM was shown (`decision_reasoning`)
4. Identify circuit breaker triggers by filtering `circuit_breaker_active = True`

This is not incidental logging — the database record IS the AgentState, stored verbatim. There is no translation layer that could lose information.

---

## Risk Engine Architecture

Risk limits live in code, not in prompts. This is explored in detail in `RISK_ARCHITECTURE.md`, but the key point is:

```python
# WRONG — prompt-based risk control (can be ignored by LLM)
prompt = "Never trade more than 0.001 ETH"

# RIGHT — code-based risk control (cannot be bypassed)
if amount_eth > HARD_LIMITS["max_trade_size_eth"]:
    raise RiskViolationError("Trade exceeds hard limit")
```

The `HARD_LIMITS` dict in `RiskEngine` is not configurable at runtime. It is a Python constant. Any trade that violates it raises an exception before the Web3 call is made.

---

## Testnet-Only Design

The system is architecturally Sepolia-only, not just operationally. There is no mainnet configuration option because:

1. **This is a public POC.** Anyone can clone and run it. Mainnet configuration would put real funds at risk the moment someone fills in a mainnet wallet.

2. **Testnet demonstrates the full architecture.** Uniswap V3 is deployed on Sepolia with the same ABI as mainnet. The swap mechanics are identical. The only difference is token value.

3. **Production migration is a config change.** To move to mainnet: update `ALCHEMY_RPC_URL` to mainnet, update contract addresses, increase `MAX_TRADE_SIZE_ETH` (after proper risk review). The code does not change.

---

## Production Evolution Path

This POC demonstrates the architecture. Production requires:

1. **MEV protection**: Private mempool via Flashbots. Public mempool broadcasts transaction data that front-runners can exploit. Flashbots bundles go direct to validators.

2. **Job queue**: Replace APScheduler with Celery + Redis for reliability, distributed execution, and dead letter queues.

3. **Database**: Replace SQLite with PostgreSQL. The SQLAlchemy ORM makes this one `DATABASE_URL` change.

4. **Multi-wallet support**: Separate execution wallets per strategy, with a treasury wallet that funds them.

5. **Price oracle**: Replace subgraph dependency with Chainlink price feeds for manipulation-resistant prices.

6. **Simulation**: Before executing, simulate the trade with `eth_call` to verify expected outcome.

7. **Monitoring**: Prometheus metrics, Grafana dashboards, PagerDuty alerts on circuit breaker activation.
