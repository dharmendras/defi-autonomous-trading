"""
Shared pytest fixtures for all test modules.

All external dependencies are mocked so tests pass without:
- A real Groq API key
- A real Alchemy RPC endpoint
- A real Sepolia wallet with ETH
- Any network access

The mock implementations return realistic values that match
the data contracts each component expects.
"""

import asyncio
import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import pytest_asyncio

from app.state.agent_state import AgentState


# ── Pytest configuration ──────────────────────────────────────────────────────
def pytest_configure(config):
    """Register custom pytest markers."""
    config.addinivalue_line("markers", "asyncio: mark test as async")


@pytest.fixture(scope="session")
def event_loop():
    """Create a session-scoped event loop for all async tests."""
    loop = asyncio.new_event_loop()
    yield loop
    loop.close()


# ── Mock data fixtures ────────────────────────────────────────────────────────
@pytest.fixture
def sample_price_data():
    """Return a realistic mock ETH price response."""
    return {
        "price_usd": 2847.32,
        "price_change_1h": 1.24,
        "source": "mock",
    }


@pytest.fixture
def sample_liquidity_data():
    """Return a realistic mock pool liquidity response."""
    return {
        "liquidity_usd": 4_230_000.0,
        "volume_24h_usd": 890_000.0,
        "pool_address": "0x6Ce0896eAE6D4BD668fDe41BB784548fb8F59b50",
        "source": "mock",
    }


@pytest.fixture
def sample_sentiment_data():
    """Return a neutral market sentiment response."""
    return {
        "fear_greed_index": 45,
        "sentiment_label": "neutral",
        "headlines": [
            "Ethereum gas fees hit 6-month low",
            "DeFi TVL recovers to $80B",
            "Layer 2 adoption accelerates",
        ],
    }


@pytest.fixture
def base_agent_state() -> AgentState:
    """Return a fully initialized AgentState with realistic values for testing."""
    return {
        "cycle_id": "test-cycle-001",
        "timestamp": "2025-01-15T14:23:01+00:00",
        "cycle_number": 1,
        "eth_price_usd": 2847.32,
        "eth_price_change_1h": 1.24,
        "pool_liquidity_usd": 4_230_000.0,
        "volume_24h_usd": 890_000.0,
        "fear_greed_index": 45,
        "sentiment_label": "neutral",
        "news_headlines": ["ETH gas fees low", "DeFi TVL recovers"],
        "risk_score": 0.0,
        "risk_flags": [],
        "circuit_breaker_active": False,
        "position_size_eth": 0.001,
        "decision": "HOLD",
        "decision_confidence": 0.0,
        "decision_reasoning": "",
        "decision_summary": "",
        "trade_executed": False,
        "tx_hash": "",
        "tx_status": "skipped",
        "execution_reason": "",
        "gas_used": 0,
        "gas_price_gwei": 0.0,
        "errors": [],
        "status": "running",
    }


@pytest.fixture
def high_risk_state(base_agent_state) -> AgentState:
    """Return a state with high risk conditions (high volatility + low liquidity)."""
    state = base_agent_state.copy()
    state["eth_price_change_1h"] = 5.5  # HIGH_VOLATILITY
    state["pool_liquidity_usd"] = 50_000.0  # LOW_LIQUIDITY
    state["fear_greed_index"] = 12  # EXTREME_SENTIMENT
    return state


# ── Mock external service fixtures ───────────────────────────────────────────
@pytest.fixture
def mock_groq_client():
    """
    Mock Groq LLM client that returns a valid BUY decision JSON.

    Tests can override the return value to simulate different decisions.
    """
    with patch("app.llm.groq_client.GroqClient") as MockGroq:
        instance = MockGroq.return_value
        instance.complete.return_value = json.dumps({
            "decision": "HOLD",
            "confidence": 0.72,
            "reasoning": "Mixed signals: moderate fear sentiment combined with stable liquidity suggests caution.",
            "summary": "HOLD — balanced risk/reward profile does not favor entry.",
        })
        yield instance


@pytest.fixture
def mock_buy_groq_client():
    """Mock Groq client that returns a BUY decision with high confidence."""
    with patch("app.llm.groq_client.GroqClient") as MockGroq:
        instance = MockGroq.return_value
        instance.complete.return_value = json.dumps({
            "decision": "BUY",
            "confidence": 0.82,
            "reasoning": "Positive price momentum (+1.2%) with neutral sentiment and high liquidity ($4.2M) supports a buy entry.",
            "summary": "BUY — upward momentum with sufficient liquidity.",
        })
        yield instance


@pytest.fixture
def mock_web3_client():
    """
    Mock Web3Client that simulates a connected Sepolia node.

    Returns realistic fake values for all read operations.
    Send operations return a fake transaction hash.
    """
    with patch("app.blockchain.web3_client.Web3Client") as MockWeb3:
        instance = MockWeb3.return_value
        instance.is_connected.return_value = True
        instance.get_balance.return_value = 0.05  # 0.05 ETH testnet balance
        instance.get_gas_price.return_value = 3.2   # 3.2 gwei
        instance.get_block_number.return_value = 5_234_567
        instance.send_transaction.return_value = (
            "0xabcdef1234567890abcdef1234567890abcdef1234567890abcdef1234567890"
        )
        instance.wait_for_receipt.return_value = {
            "status": 1,
            "gasUsed": 145_321,
            "transactionHash": "0xabcdef1234567890abcdef1234567890abcdef1234567890abcdef1234567890",
        }
        yield instance


@pytest.fixture
def mock_uniswap_client():
    """
    Mock UniswapClient that returns successful swap results without hitting chain.
    """
    with patch("app.blockchain.uniswap_client.UniswapClient") as MockUniswap:
        instance = MockUniswap.return_value
        instance.execute_swap.return_value = {
            "tx_hash": "0xabcdef1234567890abcdef1234567890abcdef1234567890abcdef1234567890",
            "status": "success",
            "gas_used": 145_321,
            "gas_price_gwei": 3.52,
        }
        yield instance


@pytest.fixture
def mock_price_feed():
    """Mock PriceFeed returning fixed ETH price of $2800."""
    with patch("app.data.price_feed.PriceFeed") as MockFeed:
        instance = MockFeed.return_value
        instance.get_eth_price.return_value = {
            "price_usd": 2800.0,
            "price_change_1h": 1.2,
            "source": "mock",
        }
        instance._mock_price.return_value = {
            "price_usd": 2800.0,
            "price_change_1h": 1.2,
            "source": "mock",
        }
        yield instance


@pytest.fixture
def mock_sentiment_feed():
    """Mock SentimentFeed returning neutral market (fear_greed=45)."""
    with patch("app.data.sentiment_feed.SentimentFeed") as MockSentiment:
        instance = MockSentiment.return_value
        instance.get_sentiment.return_value = {
            "fear_greed_index": 45,
            "sentiment_label": "neutral",
            "headlines": ["Headline 1", "Headline 2", "Headline 3"],
        }
        yield instance


# ── Test database fixture ─────────────────────────────────────────────────────
@pytest.fixture
def test_db_url():
    """In-memory SQLite URL for isolated test databases."""
    return "sqlite+aiosqlite:///:memory:"


@pytest_asyncio.fixture
async def test_db(test_db_url):
    """
    Create an in-memory SQLite database for each test.

    Initializes all tables and tears down after the test.
    """
    from sqlalchemy.ext.asyncio import create_async_engine
    from app.database.models import Base

    engine = create_async_engine(test_db_url)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    yield test_db_url

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()
