"""
Tests for all FastAPI REST endpoints.

Uses TestClient (synchronous) and async httpx for endpoint verification.
All database calls use an in-memory SQLite database.
"""

import pytest
import pytest_asyncio
from unittest.mock import AsyncMock, MagicMock, patch


@pytest.fixture
def client(test_db):
    """Create a FastAPI TestClient with in-memory database."""
    from fastapi.testclient import TestClient
    from app.main import app

    with patch("app.main.init_database", new_callable=AsyncMock):
        with patch("app.main.BackgroundScheduler") as MockScheduler:
            MockScheduler.return_value.running = False
            with TestClient(app, raise_server_exceptions=True) as c:
                yield c


class TestHealthEndpoint:
    """Tests for GET /health."""

    def test_health_returns_200(self, client):
        """Health endpoint always returns 200."""
        response = client.get("/health")
        assert response.status_code == 200

    def test_health_response_structure(self, client):
        """Health response has required fields."""
        response = client.get("/health")
        data = response.json()

        assert "status" in data
        assert "agent_running" in data
        assert "cycle_count" in data
        assert data["status"] == "ok"


class TestRootEndpoint:
    """Tests for GET /."""

    def test_root_returns_html(self, client):
        """Root endpoint returns HTML page."""
        response = client.get("/")
        assert response.status_code == 200
        assert "text/html" in response.headers.get("content-type", "")

    def test_root_contains_agent_title(self, client):
        """HTML page mentions the agent name."""
        response = client.get("/")
        assert "On-Chain AI Agent" in response.text


class TestAgentRoutes:
    """Tests for /api/v1/agent/* endpoints."""

    def test_agent_status_returns_200(self, client):
        """Agent status endpoint returns 200 with status field."""
        response = client.get("/api/v1/agent/status")
        assert response.status_code == 200
        data = response.json()
        assert "status" in data
        assert "agent_running" in data
        assert "cycle_count" in data

    def test_agent_stats_returns_200(self, client):
        """Agent stats endpoint returns 200 with count fields."""
        response = client.get("/api/v1/agent/stats")
        assert response.status_code == 200
        data = response.json()
        assert "total_cycles" in data
        assert "buy_count" in data
        assert "hold_count" in data


class TestDecisionRoutes:
    """Tests for /api/v1/decisions/* endpoints."""

    def test_get_decisions_empty_db(self, client):
        """Decisions list returns 200 with empty list when no data exists."""
        response = client.get("/api/v1/decisions")
        assert response.status_code == 200
        data = response.json()
        assert "decisions" in data
        assert data["decisions"] == []
        assert data["total"] == 0

    def test_get_decision_not_found(self, client):
        """Requesting non-existent decision returns 404."""
        response = client.get("/api/v1/decisions/99999")
        assert response.status_code == 404

    def test_get_latest_decision_empty_db(self, client):
        """Latest decision returns 404 when no cycles have run."""
        response = client.get("/api/v1/decisions/latest")
        assert response.status_code == 404

    def test_decisions_stats_empty_db(self, client):
        """Stats returns valid structure with all-zero counts on empty DB."""
        response = client.get("/api/v1/decisions/stats")
        assert response.status_code == 200
        data = response.json()
        assert data["total_cycles"] == 0
        assert data["buy_count"] == 0


class TestMarketRoutes:
    """Tests for /api/v1/market/* endpoints."""

    def test_get_market_snapshot_returns_200(self, client):
        """Market snapshot endpoint returns 200 with required fields."""
        response = client.get("/api/v1/market/snapshot")
        assert response.status_code == 200
        data = response.json()

        assert "eth_price_usd" in data
        assert "fear_greed_index" in data
        assert "sentiment_label" in data
        assert data["eth_price_usd"] > 0
        assert 0 <= data["fear_greed_index"] <= 100

    def test_get_market_history_empty_db(self, client):
        """Market history returns empty list when no cycles recorded."""
        response = client.get("/api/v1/market/history")
        assert response.status_code == 200
        assert response.json() == []


class TestTraceRoutes:
    """Tests for /api/v1/traces/* endpoints."""

    def test_get_latest_trace_empty_db(self, client):
        """Latest trace returns 404 on empty database."""
        response = client.get("/api/v1/traces/latest")
        assert response.status_code == 404

    def test_get_trace_not_found(self, client):
        """Requesting non-existent cycle_id returns 404."""
        response = client.get("/api/v1/traces/nonexistent-cycle-id")
        assert response.status_code == 404
