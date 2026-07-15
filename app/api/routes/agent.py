"""
Agent control and status API routes.

GET  /agent/status   — current agent state, circuit breaker, last cycle info
POST /agent/start    — start the agent loop if not already running
POST /agent/stop     — stop the agent loop gracefully
POST /agent/run      — trigger one cycle immediately (for testing)
GET  /agent/stats    — aggregate statistics across all cycles
"""

import asyncio
import logging
from typing import Any, Callable, Optional

from fastapi import APIRouter, HTTPException

from app.api.schemas import (
    AgentStatsResponse,
    AgentStatusResponse,
    StartAgentResponse,
    StopAgentResponse,
)
from app.database.repository import DecisionRepository

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/agent", tags=["agent"])

# Shared state reference — set by main.py at startup
_agent_state_ref: dict = {"running": False, "cycle_count": 0, "scheduler": None}
_agent_cycle_fn: Optional[Callable] = None


def set_agent_cycle_fn(fn: Callable) -> None:
    """Register the async agent_cycle function from main.py for manual triggering."""
    global _agent_cycle_fn
    _agent_cycle_fn = fn


def set_agent_state_ref(ref: dict) -> None:
    """
    Register the shared agent state dict from main.py.

    Args:
        ref: Mutable dict containing running, cycle_count, and scheduler keys.
    """
    global _agent_state_ref
    _agent_state_ref = ref


@router.get("/status", response_model=AgentStatusResponse)
async def get_agent_status() -> AgentStatusResponse:
    """
    Return the current agent status including last decision and circuit breaker.

    Returns 200 with current status. Never returns 404 — status is always available.
    """
    repo = DecisionRepository()
    latest = await repo.get_latest_decision()

    from app.config import get_settings
    settings = get_settings()

    return AgentStatusResponse(
        status="running" if _agent_state_ref["running"] else "stopped",
        agent_running=_agent_state_ref["running"],
        cycle_count=_agent_state_ref.get("cycle_count", 0),
        circuit_breaker_active=latest.get("circuit_breaker_active", False) if latest else False,
        last_cycle_id=latest.get("cycle_id") if latest else None,
        last_decision=latest.get("decision") if latest else None,
        last_cycle_timestamp=latest.get("timestamp") if latest else None,
        loop_interval_seconds=settings.agent_loop_interval_seconds,
    )


@router.post("/start", response_model=StartAgentResponse)
async def start_agent() -> StartAgentResponse:
    """
    Start the agent loop if it is not already running.

    Returns 200 on success. Returns 400 if already running.
    """
    if _agent_state_ref["running"]:
        raise HTTPException(status_code=400, detail="Agent is already running")

    scheduler = _agent_state_ref.get("scheduler")
    if scheduler:
        if scheduler.running:
            scheduler.resume()
        else:
            scheduler.start()
        _agent_state_ref["running"] = True
        logger.info("Agent loop started via API")
        return StartAgentResponse(success=True, message="Agent loop started")

    return StartAgentResponse(success=False, message="Scheduler not available")


@router.post("/stop", response_model=StopAgentResponse)
async def stop_agent() -> StopAgentResponse:
    """
    Stop the agent loop gracefully.

    Waits for the current cycle to complete before stopping.
    Returns 200 on success. Returns 400 if not currently running.
    """
    if not _agent_state_ref["running"]:
        raise HTTPException(status_code=400, detail="Agent is not running")

    scheduler = _agent_state_ref.get("scheduler")
    if scheduler and scheduler.running:
        scheduler.pause()
        _agent_state_ref["running"] = False
        logger.info("Agent loop stopped via API")
        return StopAgentResponse(success=True, message="Agent loop paused gracefully")

    return StopAgentResponse(success=False, message="Scheduler not available")


@router.post("/run")
async def run_cycle_now() -> dict:
    """
    Trigger one agent cycle immediately (for testing / manual override).

    Does not affect the scheduled loop — the next interval fires as normal.
    Returns 400 if no cycle function is registered.
    """
    if _agent_cycle_fn is None:
        raise HTTPException(status_code=400, detail="Cycle function not registered")
    asyncio.create_task(_agent_cycle_fn())
    return {"success": True, "message": "Cycle triggered — check /api/v1/decisions/latest"}


@router.get("/stats", response_model=AgentStatsResponse)
async def get_agent_stats() -> AgentStatsResponse:
    """
    Return aggregate statistics across all recorded agent cycles.

    Returns counts of each decision type, trade outcomes, and win rate.
    """
    repo = DecisionRepository()
    stats = await repo.get_stats()
    return AgentStatsResponse(**stats)
