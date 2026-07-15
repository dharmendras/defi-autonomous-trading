"""
LangGraph TypedDict state schema for one agent decision cycle.

Every field populated by every node is stored here. The final state object
is persisted verbatim to the database, making each cycle fully replayable.
Fields are initialized to safe defaults in main.py before graph invocation.
"""

from typing import TypedDict


class AgentState(TypedDict):
    """Full state carried through one agent cycle from signal collection to execution."""

    # ── Cycle metadata ────────────────────────────────────────────────────────
    cycle_id: str           # UUID4 — unique identifier for this cycle
    timestamp: str          # ISO-8601 UTC timestamp when the cycle started
    cycle_number: int       # Monotonically increasing cycle counter

    # ── Market data (populated by SignalCollector node) ───────────────────────
    eth_price_usd: float            # Current ETH/USD price
    eth_price_change_1h: float      # Percentage change over the last hour
    pool_liquidity_usd: float       # Total USD liquidity in the WETH/USDC pool
    volume_24h_usd: float           # 24-hour trading volume in USD
    fear_greed_index: int           # 0–100 (0 = extreme fear, 100 = extreme greed)
    sentiment_label: str            # "extreme_fear"|"fear"|"neutral"|"greed"|"extreme_greed"
    news_headlines: list            # Last 3 mock/simulated news headlines

    # ── Risk evaluation (populated by RiskEvaluator node) ────────────────────
    risk_score: float               # 0.0–1.0 composite risk score
    risk_flags: list                # Human-readable list of triggered risk conditions
    circuit_breaker_active: bool    # True if max losses threshold exceeded recently
    position_size_eth: float        # Safe trade size after risk-adjusted sizing

    # ── Decision (populated by DecisionMaker node) ────────────────────────────
    decision: str                   # "BUY" | "SELL" | "HOLD"
    decision_confidence: float      # LLM confidence 0.0–1.0
    decision_reasoning: str         # Full multi-sentence LLM reasoning
    decision_summary: str           # One-sentence human-readable summary

    # ── Execution (populated by Executor node) ────────────────────────────────
    trade_executed: bool            # True if a swap transaction was sent
    tx_hash: str                    # Transaction hash (empty string if not executed)
    tx_status: str                  # "success" | "failed" | "skipped"
    execution_reason: str           # Why the trade was executed, skipped, or failed
    gas_used: int                   # Actual gas consumed (0 if not executed)
    gas_price_gwei: float           # Gas price at execution time

    # ── Error tracking ────────────────────────────────────────────────────────
    errors: list                    # List of dicts: {"node": str, "error": str, "time": str}
    status: str                     # "running" | "completed" | "failed"
