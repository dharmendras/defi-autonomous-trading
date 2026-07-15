"""
Tests for each LangGraph node in isolation.

Each node is tested independently with controlled state inputs
to verify its specific transformation logic.
"""

import json
import pytest
from unittest.mock import AsyncMock, MagicMock, patch


class TestSignalCollectorNode:
    """Tests for app.agent.nodes.signal_collector.signal_collector_node."""

    def test_signal_collector_populates_state(self, base_agent_state, sample_price_data,
                                               sample_liquidity_data, sample_sentiment_data):
        """SignalCollector populates all market data fields from aggregated snapshot."""
        from app.agent.nodes.signal_collector import signal_collector_node
        from app.data.market_snapshot import MarketSnapshot, MarketSnapshotAggregator

        mock_snapshot = MarketSnapshot(
            timestamp="2025-01-15T14:23:01+00:00",
            eth_price_usd=2847.32,
            eth_price_change_1h=1.24,
            price_source="mock",
            pool_liquidity_usd=4_230_000.0,
            volume_24h_usd=890_000.0,
            pool_address="0x6Ce0",
            fear_greed_index=45,
            sentiment_label="neutral",
            news_headlines=["h1", "h2", "h3"],
            aggregation_latency_ms=150.0,
        )

        with patch.object(MarketSnapshotAggregator, "aggregate", return_value=mock_snapshot):
            result = signal_collector_node(base_agent_state)

        assert result["eth_price_usd"] == 2847.32
        assert result["eth_price_change_1h"] == 1.24
        assert result["fear_greed_index"] == 45
        assert result["sentiment_label"] == "neutral"
        assert result["pool_liquidity_usd"] == 4_230_000.0

    def test_signal_collector_handles_exception_gracefully(self, base_agent_state):
        """SignalCollector logs error to state instead of raising on failure."""
        from app.agent.nodes.signal_collector import signal_collector_node
        from app.data.market_snapshot import MarketSnapshotAggregator

        with patch.object(MarketSnapshotAggregator, "aggregate", side_effect=Exception("connection refused")):
            result = signal_collector_node(base_agent_state)

        assert len(result["errors"]) > 0
        assert result["errors"][0]["node"] == "signal_collector"
        assert "connection refused" in result["errors"][0]["error"]

    def test_signal_collector_preserves_cycle_metadata(self, base_agent_state):
        """SignalCollector does not overwrite cycle_id or cycle_number."""
        from app.agent.nodes.signal_collector import signal_collector_node
        from app.data.market_snapshot import MarketSnapshotAggregator, MarketSnapshot

        mock_snapshot = MarketSnapshot(
            timestamp="2025-01-15T14:23:01+00:00",
            eth_price_usd=2800.0, eth_price_change_1h=0.5,
            price_source="mock", pool_liquidity_usd=3_000_000.0,
            volume_24h_usd=500_000.0, pool_address="0x",
            fear_greed_index=50, sentiment_label="neutral",
            news_headlines=[], aggregation_latency_ms=100.0,
        )

        original_cycle_id = base_agent_state["cycle_id"]
        with patch.object(MarketSnapshotAggregator, "aggregate", return_value=mock_snapshot):
            result = signal_collector_node(base_agent_state)

        assert result["cycle_id"] == original_cycle_id


class TestRiskEvaluatorNode:
    """Additional integration-style tests for the risk evaluator node."""

    def test_all_flags_multiple_conditions(self, high_risk_state):
        """Multiple risk conditions simultaneously set multiple flags."""
        from app.agent.nodes.risk_evaluator import risk_evaluator_node

        with patch("app.agent.nodes.risk_evaluator._check_circuit_breaker", return_value=False):
            result = risk_evaluator_node(high_risk_state)

        # high_risk_state has 5.5% change (HIGH_VOLATILITY), $50k liq (LOW_LIQUIDITY), F&G=12 (EXTREME_SENTIMENT)
        assert "HIGH_VOLATILITY" in result["risk_flags"]
        assert "LOW_LIQUIDITY" in result["risk_flags"]
        assert "EXTREME_SENTIMENT" in result["risk_flags"]


class TestDecisionMakerNode:
    """Tests for app.agent.nodes.decision_maker.decision_maker_node."""

    def test_decision_maker_returns_hold_when_circuit_breaker_active(self, base_agent_state):
        """Circuit breaker active forces HOLD without calling the LLM."""
        from app.agent.nodes.decision_maker import decision_maker_node
        from app.llm.groq_client import GroqClient

        base_agent_state["circuit_breaker_active"] = True

        with patch.object(GroqClient, "complete") as mock_complete:
            result = decision_maker_node(base_agent_state)

        mock_complete.assert_not_called()
        assert result["decision"] == "HOLD"
        assert "circuit breaker" in result["decision_reasoning"].lower()

    def test_decision_maker_returns_hold_when_risk_too_high(self, base_agent_state):
        """Risk score > 0.7 forces HOLD without calling the LLM."""
        from app.agent.nodes.decision_maker import decision_maker_node
        from app.llm.groq_client import GroqClient

        base_agent_state["risk_score"] = 0.85

        with patch.object(GroqClient, "complete") as mock_complete:
            result = decision_maker_node(base_agent_state)

        mock_complete.assert_not_called()
        assert result["decision"] == "HOLD"

    def test_decision_maker_overrides_low_confidence_to_hold(self, base_agent_state):
        """LLM returning BUY with confidence < 0.65 is overridden to HOLD."""
        from app.agent.nodes.decision_maker import decision_maker_node
        from app.llm.groq_client import GroqClient

        base_agent_state["risk_score"] = 0.3

        low_conf_response = json.dumps({
            "decision": "BUY",
            "confidence": 0.4,
            "reasoning": "Weak signal at best.",
            "summary": "BUY with weak confidence.",
        })

        with patch.object(GroqClient, "complete", return_value=low_conf_response):
            result = decision_maker_node(base_agent_state)

        assert result["decision"] == "HOLD"
        assert "0.40" in result["decision_reasoning"] or "override" in result["decision_reasoning"].lower()

    def test_decision_maker_accepts_buy_with_high_confidence(self, base_agent_state):
        """LLM returning BUY with confidence >= 0.65 is accepted."""
        from app.agent.nodes.decision_maker import decision_maker_node
        from app.llm.groq_client import GroqClient

        base_agent_state["risk_score"] = 0.2

        buy_response = json.dumps({
            "decision": "BUY",
            "confidence": 0.82,
            "reasoning": "Strong upward momentum with low risk.",
            "summary": "BUY — momentum and risk conditions favorable.",
        })

        with patch.object(GroqClient, "complete", return_value=buy_response):
            result = decision_maker_node(base_agent_state)

        assert result["decision"] == "BUY"
        assert result["decision_confidence"] == 0.82

    def test_decision_maker_handles_malformed_json_gracefully(self, base_agent_state):
        """LLM returning invalid JSON falls back to HOLD without raising."""
        from app.agent.nodes.decision_maker import decision_maker_node
        from app.llm.groq_client import GroqClient

        base_agent_state["risk_score"] = 0.2

        with patch.object(GroqClient, "complete", return_value="This is not JSON at all."):
            result = decision_maker_node(base_agent_state)

        assert result["decision"] == "HOLD"
        assert len(result["errors"]) > 0

    def test_decision_maker_handles_markdown_wrapped_json(self, base_agent_state):
        """LLM wrapping JSON in markdown code fences is parsed correctly."""
        from app.agent.nodes.decision_maker import _parse_decision

        fenced = '```json\n{"decision": "SELL", "confidence": 0.75, "reasoning": "Test", "summary": "Test"}\n```'
        result = _parse_decision(fenced)

        assert result["decision"] == "SELL"
        assert result["confidence"] == 0.75


class TestExecutorNode:
    """Tests for app.agent.nodes.executor.executor_node."""

    def test_executor_skips_when_decision_is_hold(self, base_agent_state):
        """HOLD decision results in skipped execution without touching blockchain."""
        from app.agent.nodes.executor import executor_node
        from app.blockchain.uniswap_client import UniswapClient

        base_agent_state["decision"] = "HOLD"
        base_agent_state["decision_confidence"] = 1.0

        with patch("app.agent.nodes.executor._save_to_database"):
            with patch.object(UniswapClient, "execute_swap") as mock_swap:
                result = executor_node(base_agent_state)

        mock_swap.assert_not_called()
        assert result["trade_executed"] is False
        assert result["tx_status"] == "skipped"

    def test_executor_skips_when_confidence_too_low(self, base_agent_state):
        """Confidence < 0.65 skips execution even for BUY decision."""
        from app.agent.nodes.executor import executor_node

        base_agent_state["decision"] = "BUY"
        base_agent_state["decision_confidence"] = 0.5
        base_agent_state["position_size_eth"] = 0.001

        with patch("app.agent.nodes.executor._save_to_database"):
            result = executor_node(base_agent_state)

        assert result["trade_executed"] is False
        assert "confidence" in result["execution_reason"].lower()

    def test_executor_calls_uniswap_on_buy_decision(self, base_agent_state):
        """BUY decision with high confidence calls UniswapClient.execute_swap."""
        from app.agent.nodes.executor import executor_node
        from app.blockchain.uniswap_client import UniswapClient

        base_agent_state["decision"] = "BUY"
        base_agent_state["decision_confidence"] = 0.82
        base_agent_state["risk_score"] = 0.2
        base_agent_state["position_size_eth"] = 0.001

        mock_result = {
            "tx_hash": "0xabc123",
            "status": "success",
            "gas_used": 145000,
            "gas_price_gwei": 3.5,
        }

        with patch("app.agent.nodes.executor._save_to_database"):
            with patch("app.agent.nodes.executor.UniswapClient") as MockUniswap:
                MockUniswap.return_value.execute_swap.return_value = mock_result
                result = executor_node(base_agent_state)

        assert result["trade_executed"] is True
        assert result["tx_hash"] == "0xabc123"
        assert result["tx_status"] == "success"

    def test_executor_handles_swap_exception(self, base_agent_state):
        """Swap failure is caught and recorded — agent does not crash."""
        from app.agent.nodes.executor import executor_node

        base_agent_state["decision"] = "SELL"
        base_agent_state["decision_confidence"] = 0.80
        base_agent_state["risk_score"] = 0.2
        base_agent_state["position_size_eth"] = 0.001

        with patch("app.agent.nodes.executor._save_to_database"):
            with patch("app.agent.nodes.executor.UniswapClient") as MockUniswap:
                MockUniswap.return_value.execute_swap.side_effect = RuntimeError("RPC timeout")
                result = executor_node(base_agent_state)

        assert result["trade_executed"] is False
        assert result["tx_status"] == "failed"
        assert "RPC timeout" in result["execution_reason"]
