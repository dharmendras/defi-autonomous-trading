"""
FastAPI application entrypoint and agent loop orchestration.

Starts the APScheduler background job that runs agent_cycle() every
AGENT_LOOP_INTERVAL_SECONDS. Mounts all API routers under /api/v1.
The agent loop never crashes the server — all exceptions are caught and
logged, and the cycle completes with a HOLD decision.
"""

import asyncio
import logging
import time
from datetime import datetime, timezone
from uuid import uuid4

from apscheduler.schedulers.background import BackgroundScheduler
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse

from app.agent.graph import build_agent_graph
from app.api.routes import agent as agent_routes
from app.api.routes import decisions as decision_routes
from app.api.routes import market as market_routes
from app.api.routes import traces as trace_routes
from app.api.schemas import HealthResponse
from app.config import get_settings
from app.database.init_db import init_database
from app.database.repository import DecisionRepository
from app.observability.dashboard import AgentDashboard
from app.observability.logger import configure_logging
from app.state.agent_state import AgentState

configure_logging()
logger = logging.getLogger(__name__)
settings = get_settings()

# ── Shared mutable state between agent loop and API routes ───────────────────
_agent_state = {
    "running": False,
    "cycle_count": 0,
    "scheduler": None,
}

dashboard = AgentDashboard()

# ── FastAPI application ───────────────────────────────────────────────────────
app = FastAPI(
    title="On-Chain AI Agent",
    description="Autonomous DeFi Executor — Ethereum Sepolia Testnet",
    version="1.0.0",
    docs_url="/docs",
    redoc_url="/redoc",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Mount all routers
app.include_router(agent_routes.router, prefix="/api/v1")
app.include_router(decision_routes.router, prefix="/api/v1")
app.include_router(trace_routes.router, prefix="/api/v1")
app.include_router(market_routes.router, prefix="/api/v1")

# Pass shared state reference to the agent route handlers
agent_routes.set_agent_state_ref(_agent_state)


# ── Startup / shutdown lifecycle ─────────────────────────────────────────────
@app.on_event("startup")
async def on_startup() -> None:
    """Initialize database, start agent loop, and print startup banner."""
    await init_database()
    dashboard.print_startup_banner()

    scheduler = BackgroundScheduler(timezone="UTC")
    scheduler.add_job(
        _run_agent_cycle_sync,
        trigger="interval",
        seconds=settings.agent_loop_interval_seconds,
        id="agent_cycle",
        max_instances=1,
        coalesce=True,
    )
    scheduler.start()

    _agent_state["scheduler"] = scheduler
    _agent_state["running"] = True
    agent_routes.set_agent_cycle_fn(agent_cycle)

    logger.info(
        "Agent loop started — interval=%ds, max_trade=%.4fETH",
        settings.agent_loop_interval_seconds,
        settings.max_trade_size_eth,
    )


@app.on_event("shutdown")
async def on_shutdown() -> None:
    """Stop the APScheduler gracefully on server shutdown."""
    scheduler = _agent_state.get("scheduler")
    if scheduler and scheduler.running:
        scheduler.shutdown(wait=True)
        _agent_state["running"] = False
        logger.info("Agent scheduler stopped gracefully")


# ── Agent cycle ───────────────────────────────────────────────────────────────
def _run_agent_cycle_sync() -> None:
    """
    Synchronous wrapper for the async agent cycle, called by APScheduler.

    APScheduler runs jobs in a thread pool. This wrapper creates a new event
    loop for the async agent cycle code since the main loop may not be available
    in the background thread.
    """
    try:
        asyncio.run(agent_cycle())
    except Exception as exc:
        logger.error("Agent cycle wrapper exception: %s", exc, exc_info=True)


async def agent_cycle() -> None:
    """
    Run one complete agent decision cycle: signal → risk → decision → execution.

    This is the core orchestration function. It:
    1. Builds the LangGraph with initial state
    2. Invokes the graph (4 nodes run sequentially)
    3. Persists the final state to database
    4. Prints the Rich terminal dashboard panel
    5. Never raises — all exceptions are caught and the cycle completes

    The cycle number is monotonically increasing and stored in the database.
    """
    _agent_state["cycle_count"] += 1
    cycle_number = _agent_state["cycle_count"]
    cycle_id = str(uuid4())
    cycle_start = time.perf_counter()
    timestamp = datetime.now(timezone.utc).isoformat()

    dashboard.print_cycle_start(cycle_number, timestamp)
    logger.info("=== Agent cycle #%d starting ===", cycle_number)

    # Build initial state with all fields at safe defaults
    initial_state: AgentState = {
        "cycle_id": cycle_id,
        "timestamp": timestamp,
        "cycle_number": cycle_number,
        "eth_price_usd": 0.0,
        "eth_price_change_1h": 0.0,
        "pool_liquidity_usd": 0.0,
        "volume_24h_usd": 0.0,
        "fear_greed_index": 50,
        "sentiment_label": "neutral",
        "news_headlines": [],
        "risk_score": 0.0,
        "risk_flags": [],
        "circuit_breaker_active": False,
        "position_size_eth": 0.0,
        "decision": "HOLD",
        "decision_confidence": 0.0,
        "decision_reasoning": "Cycle not yet processed",
        "decision_summary": "Pending",
        "trade_executed": False,
        "tx_hash": "",
        "tx_status": "skipped",
        "execution_reason": "Cycle not yet processed",
        "gas_used": 0,
        "gas_price_gwei": 0.0,
        "errors": [],
        "status": "running",
    }

    try:
        graph = build_agent_graph()
        final_state = graph.invoke(initial_state)

    except Exception as exc:
        logger.error("Agent graph invocation failed: %s", exc, exc_info=True)
        final_state = initial_state
        final_state["errors"] = [{"node": "graph", "error": str(exc), "time": timestamp}]
        final_state["status"] = "failed"
        final_state["decision"] = "HOLD"
        final_state["execution_reason"] = f"Graph failure: {exc}"

    latency_ms = (time.perf_counter() - cycle_start) * 1000

    # Persist if executor hasn't already (e.g. when graph aborted early)
    if final_state.get("status") in ("running", "failed"):
        try:
            repo = DecisionRepository()
            await repo.save_decision(final_state, latency_ms)
        except Exception as db_exc:
            logger.error("Failed to save failed cycle to DB: %s", db_exc)

    # Print dashboard sections
    dashboard.print_market_snapshot(final_state)
    dashboard.print_risk_evaluation(final_state)
    dashboard.print_decision(final_state)
    dashboard.print_execution(final_state)
    dashboard.print_cycle_complete(final_state, latency_ms)

    logger.info(
        "=== Cycle #%d complete — %s (%.0fms) ===",
        cycle_number,
        final_state.get("decision", "HOLD"),
        latency_ms,
    )


# ── Root and health endpoints ─────────────────────────────────────────────────
@app.get("/", response_class=HTMLResponse, include_in_schema=False)
async def root() -> str:
    """Serve a simple HTML landing page with links to docs and API."""
    return """
    <!DOCTYPE html>
    <html>
    <head>
        <title>On-Chain AI Agent</title>
        <style>
            body { font-family: monospace; background: #0d1117; color: #c9d1d9; padding: 40px; }
            h1 { color: #58a6ff; }
            a { color: #58a6ff; }
            .box { border: 1px solid #30363d; padding: 20px; margin: 10px 0; border-radius: 6px; }
            code { background: #161b22; padding: 2px 6px; border-radius: 3px; }
        </style>
    </head>
    <body>
        <h1>On-Chain AI Agent</h1>
        <p>Autonomous DeFi Executor — Ethereum Sepolia Testnet</p>
        <p><em>LLaMA 3 70B (Groq) · Uniswap V3 · LangGraph</em></p>

        <div class="box">
            <h3>Quick Links</h3>
            <p><a href="/docs">📖 Swagger API Docs</a></p>
            <p><a href="/redoc">📋 ReDoc API Reference</a></p>
            <p><a href="/api/v1/agent/status">🤖 Agent Status</a></p>
            <p><a href="/api/v1/decisions/latest">📊 Latest Decision</a></p>
            <p><a href="/api/v1/market/snapshot">📈 Market Snapshot</a></p>
        </div>

        <div class="box">
            <h3>Architecture</h3>
            <p>SignalCollector → RiskEvaluator → DecisionMaker (LLM) → Executor (Web3)</p>
            <p>Signals: Uniswap V3 Sepolia · Fear/Greed Index · News Headlines</p>
        </div>

        <div class="box">
            <h3>Health</h3>
            <p><a href="/health"><code>GET /health</code></a></p>
        </div>
    </body>
    </html>
    """


@app.get("/health", response_model=HealthResponse)
async def health() -> HealthResponse:
    """
    Return agent health status.

    Always returns 200 — this endpoint is designed for load balancer health checks.
    """
    return HealthResponse(
        status="ok",
        agent_running=_agent_state["running"],
        cycle_count=_agent_state["cycle_count"],
        version="1.0.0",
    )
