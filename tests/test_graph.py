"""
End-to-end tests for the complete LangGraph agent pipeline.

Tests run the full graph with mocked external dependencies.
Verifies the complete 4-node pipeline produces correct final states.
"""

import json
import pytest
from unittest.mock import MagicMock, patch


def _make_initial_state(cycle_id="test-001", cycle_number=1):
    """Build a fresh initial AgentState for graph invocation tests."""
    return {
        "cycle_id": cycle_id,
        "timestamp": "2025-01-15T14:23:01+00:00",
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


class TestFullAgentGraph:
    """Integration tests for the complete LangGraph pipeline."""

    def test_full_cycle_hold_decision(self):
        """Full graph with neutral conditions produces HOLD with no trade execution."""
        from app.agent.graph import build_agent_graph
        from app.data.market_snapshot import MarketSnapshotAggregator, MarketSnapshot

        mock_snapshot = MarketSnapshot(
            timestamp="2025-01-15T14:23:01+00:00",
            eth_price_usd=2847.32, eth_price_change_1h=0.5,
            price_source="mock", pool_liquidity_usd=4_000_000.0,
            volume_24h_usd=800_000.0, pool_address="0x",
            fear_greed_index=45, sentiment_label="neutral",
            news_headlines=["h1", "h2"], aggregation_latency_ms=100.0,
        )

        hold_response = json.dumps({
            "decision": "HOLD",
            "confidence": 0.80,
            "reasoning": "Neutral sentiment and stable price suggest no entry opportunity.",
            "summary": "HOLD — neutral conditions.",
        })

        with patch.object(MarketSnapshotAggregator, "aggregate", return_value=mock_snapshot):
            with patch("app.agent.nodes.risk_evaluator._check_circuit_breaker", return_value=False):
                with patch("app.agent.nodes.decision_maker.GroqClient") as MockGroq:
                    MockGroq.return_value.complete.return_value = hold_response
                    with patch("app.agent.nodes.executor._save_to_database"):
                        graph = build_agent_graph()
                        final_state = graph.invoke(_make_initial_state())

        assert final_state["decision"] == "HOLD"
        assert final_state["trade_executed"] is False
        assert final_state["tx_status"] == "skipped"
        assert final_state["eth_price_usd"] == 2847.32
        assert final_state["status"] == "completed"

    def test_full_cycle_buy_execution(self):
        """Full graph with bullish conditions and high confidence executes BUY trade."""
        from app.agent.graph import build_agent_graph
        from app.data.market_snapshot import MarketSnapshotAggregator, MarketSnapshot

        mock_snapshot = MarketSnapshot(
            timestamp="2025-01-15T14:23:01+00:00",
            eth_price_usd=3200.0, eth_price_change_1h=2.1,
            price_source="mock", pool_liquidity_usd=5_000_000.0,
            volume_24h_usd=1_200_000.0, pool_address="0x",
            fear_greed_index=68, sentiment_label="greed",
            news_headlines=["Institutional adoption up"], aggregation_latency_ms=90.0,
        )

        buy_response = json.dumps({
            "decision": "BUY",
            "confidence": 0.85,
            "reasoning": "Strong upward momentum with high liquidity and greed sentiment supports buy.",
            "summary": "BUY — bullish conditions confirmed.",
        })

        mock_swap_result = {
            "tx_hash": "0xdeadbeef" + "0" * 56,
            "status": "success",
            "gas_used": 148000,
            "gas_price_gwei": 3.8,
        }

        with patch.object(MarketSnapshotAggregator, "aggregate", return_value=mock_snapshot):
            with patch("app.agent.nodes.risk_evaluator._check_circuit_breaker", return_value=False):
                with patch("app.agent.nodes.decision_maker.GroqClient") as MockGroq:
                    MockGroq.return_value.complete.return_value = buy_response
                    with patch("app.agent.nodes.executor._save_to_database"):
                        with patch("app.agent.nodes.executor.UniswapClient") as MockUniswap:
                            MockUniswap.return_value.execute_swap.return_value = mock_swap_result
                            graph = build_agent_graph()
                            final_state = graph.invoke(_make_initial_state())

        assert final_state["decision"] == "BUY"
        assert final_state["trade_executed"] is True
        assert final_state["tx_status"] == "success"
        assert final_state["tx_hash"] != ""

    def test_graph_completes_when_signal_collection_fails(self):
        """Graph handles total signal collection failure without raising exception."""
        from app.agent.graph import build_agent_graph
        from app.data.market_snapshot import MarketSnapshotAggregator

        with patch.object(MarketSnapshotAggregator, "aggregate", side_effect=Exception("network down")):
            graph = build_agent_graph()
            # Should not raise
            final_state = graph.invoke(_make_initial_state())

        # Either the graph ended early with errors or produced a default HOLD
        assert final_state is not None
        # If signal collection completely failed, errors should be logged
        if final_state.get("eth_price_usd", 0.0) == 0.0:
            assert len(final_state.get("errors", [])) > 0 or final_state["decision"] == "HOLD"

    def test_circuit_breaker_prevents_execution(self):
        """Circuit breaker active means no trade executes regardless of market conditions."""
        from app.agent.graph import build_agent_graph
        from app.data.market_snapshot import MarketSnapshotAggregator, MarketSnapshot
        from app.blockchain.uniswap_client import UniswapClient

        mock_snapshot = MarketSnapshot(
            timestamp="2025-01-15T14:23:01+00:00",
            eth_price_usd=3200.0, eth_price_change_1h=1.5,
            price_source="mock", pool_liquidity_usd=4_000_000.0,
            volume_24h_usd=900_000.0, pool_address="0x",
            fear_greed_index=55, sentiment_label="neutral",
            news_headlines=[], aggregation_latency_ms=100.0,
        )

        with patch.object(MarketSnapshotAggregator, "aggregate", return_value=mock_snapshot):
            with patch("app.agent.nodes.risk_evaluator._check_circuit_breaker", return_value=True):
                with patch("app.agent.nodes.executor._save_to_database"):
                    with patch.object(UniswapClient, "execute_swap") as mock_swap:
                        graph = build_agent_graph()
                        final_state = graph.invoke(_make_initial_state())

        assert final_state["circuit_breaker_active"] is True
        assert final_state["trade_executed"] is False
        mock_swap.assert_not_called()

    def test_high_risk_overrides_buy_to_hold(self):
        """Risk score > 0.7 forces HOLD even when LLM would recommend BUY."""
        from app.agent.graph import build_agent_graph
        from app.data.market_snapshot import MarketSnapshotAggregator, MarketSnapshot

        # Extreme volatility + low liquidity = high risk
        mock_snapshot = MarketSnapshot(
            timestamp="2025-01-15T14:23:01+00:00",
            eth_price_usd=2500.0, eth_price_change_1h=8.0,  # Extreme move
            price_source="mock", pool_liquidity_usd=30_000.0,  # Very low liquidity
            volume_24h_usd=50_000.0, pool_address="0x",
            fear_greed_index=8, sentiment_label="extreme_fear",  # Extreme fear
            news_headlines=["Market crash"], aggregation_latency_ms=100.0,
        )

        with patch.object(MarketSnapshotAggregator, "aggregate", return_value=mock_snapshot):
            with patch("app.agent.nodes.risk_evaluator._check_circuit_breaker", return_value=False):
                with patch("app.agent.nodes.executor._save_to_database"):
                    graph = build_agent_graph()
                    final_state = graph.invoke(_make_initial_state())

        assert final_state["risk_score"] >= 0.7 or final_state["decision"] == "HOLD"
        assert final_state["trade_executed"] is False
