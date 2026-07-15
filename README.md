# On-Chain AI Agent: Autonomous DeFi Executor

> POC 2 — LLaMA 3.3 70B (Groq) + LangGraph + Uniswap V3 + Sepolia Testnet

An autonomous AI agent that monitors DeFi protocol signals, reasons about them using LLaMA 3.3 70B, and executes token swaps on Ethereum Sepolia testnet — entirely with free services, no credit card required.

> **Based on production experience:** This POC is based on two production systems: **Stretus** (multi-asset strategy automation platform with AI-driven signal processing and live execution) and **Trenches AI** (AI-powered token discovery and automated trading on Solana and EVM chains). This POC demonstrates the core architecture pattern on Sepolia testnet.

---

## What This System Does

Every 60 seconds, the agent runs a complete decision cycle:

1. **Collects signals** — ETH price from Uniswap V3 subgraph, pool liquidity from on-chain contract, market sentiment (fear/greed index + news)
2. **Evaluates risk** — pure-Python rules check for HIGH_VOLATILITY, LOW_LIQUIDITY, EXTREME_SENTIMENT, and circuit breaker status
3. **Reasons with LLM** — LLaMA 3.3 70B via Groq analyzes market context and returns a structured BUY/SELL/HOLD decision with reasoning
4. **Executes on-chain** — if decision is actionable and risk is acceptable, calls Uniswap V3 SwapRouter on Sepolia
5. **Logs everything** — complete decision state saved to SQLite with full reasoning trace
6. **Exposes REST API** — query decision history, agent status, and live market data

---

## Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                       ON-CHAIN AI AGENT                          │
│                                                                   │
│  Data Sources: Uniswap V3 Subgraph · Pool Contract · Sentiment  │
│                             │                                     │
│    ┌────────────────────────▼──────────────────────────────┐    │
│    │           LANGGRAPH STATE MACHINE (4 nodes)            │    │
│    │                                                         │    │
│    │  [SignalCollector] → [RiskEvaluator]                   │    │
│    │  (aggregate feeds)   (code rules, circuit breaker)     │    │
│    │                            │                            │    │
│    │                   [DecisionMaker]                       │    │
│    │                   (LLaMA 3.3 70B via Groq)             │    │
│    │                            │                            │    │
│    │                   [Executor]                            │    │
│    │                   (Web3.py → Uniswap V3 Sepolia)       │    │
│    └────────────────────────────────────────────────────────┘    │
│                                                                   │
│  Persistence: SQLite (decision log)                               │
│  API: FastAPI REST (/api/v1/decisions, /agent/status, /market)   │
│  Dashboard: Rich terminal output on every cycle                   │
└─────────────────────────────────────────────────────────────────┘
```

**Critical design:** The LLM produces a JSON decision. It does NOT call the blockchain. The Executor node reads the decision and calls Web3.py. This separation means LLM output is always validated by the risk engine before any on-chain action.

---

## Quick Start

### Prerequisites: 3 Free Service Signups (No Credit Card)

| Service | What It Provides | Signup |
|---------|-----------------|--------|
| **Groq** | LLaMA 3.3 70B inference (free tier) | https://console.groq.com |
| **Alchemy** | Sepolia RPC endpoint (free tier) | https://alchemy.com |
| **Sepolia Faucet** | Free test ETH (no real value) | https://sepoliafaucet.com |

You also need a throwaway Ethereum wallet for testing. Generate one in MetaMask or any wallet app. **Never use a wallet with real funds.**

### Installation

```bash
# 1. Clone the repo
git clone <repo-url>
cd onchain-ai-agent

# 2. Create a virtual environment
#    NOTE: if your path contains a colon (:), create the venv outside the project:
#    python3 -m venv ~/onchain-agent-venv && source ~/onchain-agent-venv/bin/activate
python3 -m venv venv && source venv/bin/activate

# 3. Install dependencies
pip install --no-cache-dir -r requirements.txt

# 4. Fill in your keys
cp .env.example .env
nano .env
```

Fill in these 4 values in `.env`:
```bash
GROQ_API_KEY=gsk_...              # From console.groq.com → API Keys
ALCHEMY_RPC_URL=https://...       # From alchemy.com → Sepolia app → HTTPS URL
AGENT_WALLET_ADDRESS=0x...        # Your throwaway testnet wallet address
AGENT_WALLET_PRIVATE_KEY=0x...    # Private key for that wallet (testnet only!)
```

```bash
# 5. Start the agent
PYTHONPATH=. uvicorn app.main:app --port 8000
```

The agent starts, prints the startup banner, and begins cycling every 60 seconds.

---

## Where to See Output

### 1. Terminal (Rich dashboard — every cycle)
The terminal prints a formatted panel for each cycle showing market signals, risk score, LLM decision, and execution result.

### 2. REST API (structured JSON)
```bash
# What the LLM decided and why
curl http://localhost:8000/api/v1/decisions/latest

# BUY/SELL/HOLD counts and win rate
curl http://localhost:8000/api/v1/agent/stats

# Live market snapshot
curl http://localhost:8000/api/v1/market/snapshot

# Interactive API explorer
open http://localhost:8000/docs
```

### 3. Log file
```
logs/agent.log   — full structured log of every cycle
```

### 4. SQLite database
```bash
sqlite3 agent_decisions.db \
  "SELECT cycle_number, decision, confidence, execution_reason FROM decisions ORDER BY id DESC LIMIT 10;"
```

---

## Terminal Dashboard

On every cycle, you see:

```
─── CYCLE #47  2025-01-15T14:23:01+00:00

╭─ MARKET SIGNALS ──────────────────────────────────╮
│ ETH Price:    $2,847.32  (+1.24% 1h)               │
│ Liquidity:    $4,230,000 USD                        │
│ 24h Volume:   $890,000 USD                          │
│ Fear/Greed:   42/100  Fear                          │
╰────────────────────────────────────────────────────╯

╭─ RISK EVALUATION ─────────────────────────────────╮
│ Risk Score:       0.32  [LOW]                       │
│ Flags:            None                              │
│ Circuit Breaker:  Inactive                          │
│ Position Size:    0.001000 ETH                      │
╰────────────────────────────────────────────────────╯

╭─ DECISION ────────────────────────────────────────╮
│ Action:     HOLD  confidence: 0.71  [███████░░░]   │
│ Summary:    HOLD — fear sentiment offsets momentum  │
╰────────────────────────────────────────────────────╯

╭─ EXECUTION ───────────────────────────────────────╮
│ Status:  SKIPPED                                    │
│ Detail:  Agent decided HOLD                         │
╰────────────────────────────────────────────────────╯

  ─── Cycle complete in 3,241ms ───
```

---

## REST API Reference

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/health` | GET | Agent health + cycle count |
| `/api/v1/agent/status` | GET | Status, circuit breaker, last decision |
| `/api/v1/agent/start` | POST | Resume agent loop |
| `/api/v1/agent/stop` | POST | Pause agent loop |
| `/api/v1/agent/run` | POST | Trigger one cycle immediately |
| `/api/v1/agent/stats` | GET | BUY/SELL/HOLD counts, win rate |
| `/api/v1/decisions` | GET | Paginated decision history |
| `/api/v1/decisions/latest` | GET | Most recent decision with full reasoning |
| `/api/v1/decisions/{id}` | GET | Single decision by ID |
| `/api/v1/decisions/stats` | GET | Aggregate statistics |
| `/api/v1/traces/{cycle_id}` | GET | Full state trace for a cycle |
| `/api/v1/traces/latest` | GET | Latest cycle trace |
| `/api/v1/market/snapshot` | GET | Live market data |
| `/api/v1/market/history` | GET | Historical price snapshots |

Interactive docs at `/docs` (Swagger) and `/redoc`.

---

## Project Structure

```
onchain-ai-agent/
├── .env.example                # Environment configuration template
├── requirements.txt            # Pinned dependencies
├── pytest.ini                  # Test configuration
│
├── app/
│   ├── main.py                 # FastAPI app + APScheduler agent loop
│   ├── config.py               # Pydantic settings with safety validators
│   ├── state/agent_state.py    # LangGraph TypedDict state schema
│   │
│   ├── data/                   # Market signal feeds
│   │   ├── price_feed.py       # Uniswap V3 subgraph → ETH price
│   │   ├── liquidity_monitor.py # Pool contract → liquidity depth
│   │   ├── sentiment_feed.py   # Fear/greed index + news headlines
│   │   └── market_snapshot.py  # Concurrent aggregation of all feeds
│   │
│   ├── agent/                  # LangGraph pipeline
│   │   ├── nodes/
│   │   │   ├── signal_collector.py  # Node 1: aggregate market data
│   │   │   ├── risk_evaluator.py    # Node 2: code-based risk scoring
│   │   │   ├── decision_maker.py    # Node 3: LLM reasoning → BUY/SELL/HOLD
│   │   │   └── executor.py          # Node 4: Web3 swap or skip
│   │   ├── conditions.py       # Conditional edge routing logic
│   │   └── graph.py            # LangGraph StateGraph definition
│   │
│   ├── blockchain/             # Ethereum interaction
│   │   ├── web3_client.py      # Web3.py Sepolia connection + retry
│   │   ├── uniswap_client.py   # Uniswap V3 swap execution
│   │   ├── gas_estimator.py    # Gas cost + profitability checks
│   │   └── contracts/          # Uniswap V3 + ERC20 ABIs
│   │
│   ├── llm/                    # LLM integration
│   │   ├── groq_client.py      # LangChain-Groq wrapper
│   │   └── prompts.py          # System + user prompt templates
│   │
│   ├── risk/risk_engine.py     # Hard limits + circuit breaker (READ THIS)
│   │
│   ├── database/               # SQLite persistence
│   │   ├── models.py           # SQLAlchemy ORM models
│   │   ├── repository.py       # Async CRUD operations
│   │   └── init_db.py          # Table creation on startup
│   │
│   ├── observability/          # Logging + terminal dashboard
│   │   ├── logger.py           # Structured JSON file logging
│   │   └── dashboard.py        # Rich terminal output
│   │
│   └── api/                    # FastAPI REST API
│       ├── schemas.py          # Pydantic request/response models
│       └── routes/             # agent, decisions, traces, market
│
├── tests/                      # pytest test suite (mocked blockchain)
│   ├── conftest.py             # Shared fixtures
│   ├── test_data_feeds.py
│   ├── test_risk_engine.py
│   ├── test_agent_nodes.py
│   ├── test_graph.py
│   ├── test_blockchain.py
│   └── test_api.py
│
└── docs/
    ├── ARCHITECTURE.md         # System design document
    ├── RISK_ARCHITECTURE.md    # Why code beats prompts for risk limits
    ├── LESSONS_LEARNED.md      # Production war stories
    ├── AGENT_DECISION_FLOW.md  # Step-by-step decision walkthrough
    ├── PRODUCTION_NOTES.md     # What changes before mainnet
    └── ADR/                    # Architecture Decision Records
```

---

## Risk & Safety

**This system is for Sepolia testnet only.** The following guards are built-in:

| Guard | Where | What it does |
|-------|-------|-------------|
| `MAX_TRADE_SIZE_ETH ≤ 0.01` | `config.py` validator | Rejects any config above 0.01 ETH at startup |
| Hard limit check | `risk_engine.py` | Raises before any blockchain call |
| Gas profitability | `gas_estimator.py` | Blocks trades where gas cost > trade size / 10 |
| Circuit breaker | `risk_evaluator_node` | 3 losses/60 min → halt all trading |
| LLM cannot call Web3 | Architecture | Only Executor node touches blockchain |
| Default to HOLD | `decision_maker_node` | Any LLM failure defaults to no-trade |

Read `docs/RISK_ARCHITECTURE.md` for the full risk system design.

---

## Technology Stack

| Component | Technology | Why |
|-----------|-----------|-----|
| Agent loop | LangGraph 0.2.x | Explicit state, conditional edges, testable nodes |
| LLM reasoning | LLaMA 3.3 70B via Groq | Fast inference, free tier, structured output |
| Blockchain | Web3.py 6.19 + Sepolia | Industry standard EVM library |
| DEX | Uniswap V3 | Deepest liquidity, standard ABI |
| Database | SQLite + aiosqlite | Zero infrastructure for POC |
| API | FastAPI + Pydantic v2 | Async, typed, auto-documented |
| Scheduling | APScheduler 3.x | In-process, no external dependencies |
| Terminal UI | Rich | Live cycle dashboard |

---

## Running Tests

```bash
# All 72 tests — no real API keys or network needed
PYTHONPATH=. pytest tests/ -v

# Specific modules
PYTHONPATH=. pytest tests/test_risk_engine.py -v
PYTHONPATH=. pytest tests/test_graph.py -v

# With coverage
pip install pytest-cov
PYTHONPATH=. pytest tests/ --cov=app --cov-report=term-missing
```

All tests pass with mocked blockchain and LLM dependencies.

---

## Free Service Links

1. **Groq API** (LLM inference): https://console.groq.com
2. **Alchemy** (Sepolia RPC): https://alchemy.com
3. **Sepolia Faucet** (free test ETH): https://sepoliafaucet.com

---

## Documentation

- [Architecture](docs/ARCHITECTURE.md) — System design with ASCII diagram
- [Agent Decision Flow](docs/AGENT_DECISION_FLOW.md) — Step-by-step cycle walkthrough
- [Risk Architecture](docs/RISK_ARCHITECTURE.md) — Why hard limits live in code, not prompts
- [Production Notes](docs/PRODUCTION_NOTES.md) — What changes before mainnet
- [Lessons Learned](docs/LESSONS_LEARNED.md) — Production war stories
- [ADRs](docs/ADR/) — Architecture Decision Records for key choices

---

## License

MIT — use freely for learning, portfolio, and production reference.
