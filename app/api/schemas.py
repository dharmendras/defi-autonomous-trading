"""
Pydantic v2 request/response schemas for all API endpoints.

Schemas are separate from ORM models — they define the API contract
and can evolve independently of the database schema.
"""

from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, Field


class HealthResponse(BaseModel):
    """Response for the /health endpoint."""
    status: str = "ok"
    agent_running: bool
    cycle_count: int
    version: str = "1.0.0"


class AgentStatusResponse(BaseModel):
    """Detailed agent status including circuit breaker and last cycle info."""
    status: str
    agent_running: bool
    cycle_count: int
    circuit_breaker_active: bool
    last_cycle_id: Optional[str] = None
    last_decision: Optional[str] = None
    last_cycle_timestamp: Optional[str] = None
    loop_interval_seconds: int


class AgentStatsResponse(BaseModel):
    """Aggregated statistics across all recorded agent cycles."""
    total_cycles: int
    buy_count: int
    sell_count: int
    hold_count: int
    trade_success_count: int
    trade_fail_count: int
    trade_skip_count: int
    win_rate_pct: float


class DecisionSummary(BaseModel):
    """Lightweight decision record for list endpoints."""
    id: int
    cycle_id: str
    cycle_number: int
    timestamp: Optional[str] = None
    eth_price_usd: float
    fear_greed_index: int
    risk_score: float
    decision: str
    confidence: float
    summary: str
    trade_executed: bool
    tx_status: str
    cycle_latency_ms: float


class DecisionDetail(DecisionSummary):
    """Full decision record including reasoning and execution details."""
    eth_price_change_1h: float
    pool_liquidity_usd: float
    volume_24h_usd: float
    sentiment_label: str
    risk_flags: list
    circuit_breaker_active: bool
    position_size_eth: float
    reasoning: str
    tx_hash: Optional[str] = None
    gas_used: Optional[int] = None
    gas_price_gwei: Optional[float] = None
    execution_reason: str
    errors: list
    status: str


class DecisionListResponse(BaseModel):
    """Paginated list of decisions."""
    decisions: list[DecisionSummary]
    total: int
    page: int = 1
    limit: int = 20


class MarketSnapshotResponse(BaseModel):
    """Current market snapshot as seen by the agent."""
    timestamp: str
    eth_price_usd: float
    eth_price_change_1h: float
    price_source: str
    pool_liquidity_usd: float
    volume_24h_usd: float
    fear_greed_index: int
    sentiment_label: str
    news_headlines: list[str]


class TraceResponse(BaseModel):
    """Full agent state trace for a single cycle."""
    cycle_id: str
    cycle_number: int
    timestamp: str
    eth_price_usd: float
    eth_price_change_1h: float
    pool_liquidity_usd: float
    volume_24h_usd: float
    fear_greed_index: int
    sentiment_label: str
    news_headlines: list
    risk_score: float
    risk_flags: list
    circuit_breaker_active: bool
    position_size_eth: float
    decision: str
    decision_confidence: float
    decision_reasoning: str
    decision_summary: str
    trade_executed: bool
    tx_hash: Optional[str] = None
    tx_status: str
    execution_reason: str
    gas_used: Optional[int] = None
    gas_price_gwei: Optional[float] = None
    errors: list
    status: str


class StartAgentResponse(BaseModel):
    """Response after starting the agent loop."""
    success: bool
    message: str


class StopAgentResponse(BaseModel):
    """Response after stopping the agent loop."""
    success: bool
    message: str
