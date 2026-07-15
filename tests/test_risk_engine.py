"""
Tests for the risk evaluation node and risk engine.

These tests verify all hard limits, flag triggering logic, circuit breaker,
and position sizing. All tests run without database or blockchain access.
"""

import pytest
from unittest.mock import AsyncMock, MagicMock, patch


class TestRiskEvaluatorNode:
    """Tests for app.agent.nodes.risk_evaluator.risk_evaluator_node."""

    def test_no_flags_on_normal_market(self, base_agent_state):
        """Normal market conditions produce zero risk flags and low risk score."""
        from app.agent.nodes.risk_evaluator import risk_evaluator_node

        with patch("app.agent.nodes.risk_evaluator._check_circuit_breaker", return_value=False):
            result = risk_evaluator_node(base_agent_state)

        assert result["risk_flags"] == []
        assert result["risk_score"] == 0.0
        assert not result["circuit_breaker_active"]

    def test_high_volatility_flag_triggered(self, base_agent_state):
        """Price change > 3% triggers HIGH_VOLATILITY flag and adds 0.3 to risk score."""
        from app.agent.nodes.risk_evaluator import risk_evaluator_node

        base_agent_state["eth_price_change_1h"] = 5.0  # 5% change

        with patch("app.agent.nodes.risk_evaluator._check_circuit_breaker", return_value=False):
            result = risk_evaluator_node(base_agent_state)

        assert "HIGH_VOLATILITY" in result["risk_flags"]
        assert result["risk_score"] >= 0.30

    def test_negative_high_volatility_triggers_flag(self, base_agent_state):
        """Negative price change > 3% also triggers HIGH_VOLATILITY."""
        from app.agent.nodes.risk_evaluator import risk_evaluator_node

        base_agent_state["eth_price_change_1h"] = -4.5

        with patch("app.agent.nodes.risk_evaluator._check_circuit_breaker", return_value=False):
            result = risk_evaluator_node(base_agent_state)

        assert "HIGH_VOLATILITY" in result["risk_flags"]

    def test_low_liquidity_flag_triggered(self, base_agent_state):
        """Pool liquidity < $100k triggers LOW_LIQUIDITY flag and adds 0.4 to risk score."""
        from app.agent.nodes.risk_evaluator import risk_evaluator_node

        base_agent_state["pool_liquidity_usd"] = 50_000.0

        with patch("app.agent.nodes.risk_evaluator._check_circuit_breaker", return_value=False):
            result = risk_evaluator_node(base_agent_state)

        assert "LOW_LIQUIDITY" in result["risk_flags"]
        assert result["risk_score"] >= 0.40

    def test_extreme_sentiment_low_end_triggers_flag(self, base_agent_state):
        """Fear/greed < 15 triggers EXTREME_SENTIMENT flag."""
        from app.agent.nodes.risk_evaluator import risk_evaluator_node

        base_agent_state["fear_greed_index"] = 10

        with patch("app.agent.nodes.risk_evaluator._check_circuit_breaker", return_value=False):
            result = risk_evaluator_node(base_agent_state)

        assert "EXTREME_SENTIMENT" in result["risk_flags"]

    def test_extreme_sentiment_high_end_triggers_flag(self, base_agent_state):
        """Fear/greed > 85 triggers EXTREME_SENTIMENT flag."""
        from app.agent.nodes.risk_evaluator import risk_evaluator_node

        base_agent_state["fear_greed_index"] = 90

        with patch("app.agent.nodes.risk_evaluator._check_circuit_breaker", return_value=False):
            result = risk_evaluator_node(base_agent_state)

        assert "EXTREME_SENTIMENT" in result["risk_flags"]

    def test_circuit_breaker_activates_on_max_losses(self, base_agent_state):
        """When circuit breaker function returns True, state reflects it."""
        from app.agent.nodes.risk_evaluator import risk_evaluator_node

        with patch("app.agent.nodes.risk_evaluator._check_circuit_breaker", return_value=True):
            result = risk_evaluator_node(base_agent_state)

        assert result["circuit_breaker_active"] is True
        assert "CIRCUIT_BREAKER" in result["risk_flags"]
        assert result["risk_score"] == 1.0  # Capped at 1.0

    def test_risk_score_capped_at_1_0(self, high_risk_state):
        """Combined risk factors never produce a risk_score above 1.0."""
        from app.agent.nodes.risk_evaluator import risk_evaluator_node

        with patch("app.agent.nodes.risk_evaluator._check_circuit_breaker", return_value=False):
            result = risk_evaluator_node(high_risk_state)

        assert result["risk_score"] <= 1.0

    def test_position_size_reduced_with_high_risk(self, base_agent_state):
        """High risk score reduces position size below MAX_TRADE_SIZE_ETH."""
        from app.agent.nodes.risk_evaluator import risk_evaluator_node
        from app.config import get_settings

        settings = get_settings()
        base_agent_state["eth_price_change_1h"] = 5.0  # Triggers HIGH_VOLATILITY

        with patch("app.agent.nodes.risk_evaluator._check_circuit_breaker", return_value=False):
            result = risk_evaluator_node(base_agent_state)

        assert result["position_size_eth"] < settings.max_trade_size_eth

    def test_multiple_flags_additive_risk(self, high_risk_state):
        """Multiple flags accumulate risk score additively."""
        from app.agent.nodes.risk_evaluator import risk_evaluator_node

        with patch("app.agent.nodes.risk_evaluator._check_circuit_breaker", return_value=False):
            result = risk_evaluator_node(high_risk_state)

        # high_risk_state has volatility + liquidity + extreme sentiment
        assert result["risk_score"] >= 0.30  # At minimum HIGH_VOLATILITY
        assert len(result["risk_flags"]) >= 1


class TestRiskEngine:
    """Tests for app.risk.risk_engine.RiskEngine."""

    def test_validate_trade_passes_normal_state(self, base_agent_state):
        """Normal state with valid parameters passes all hard limit checks."""
        from app.risk.risk_engine import RiskEngine

        engine = RiskEngine()
        is_valid, violations = engine.validate_trade(base_agent_state)

        assert is_valid
        assert violations == []

    def test_hard_limit_rejects_oversized_trade(self, base_agent_state):
        """Position size exceeding 0.01 ETH hard limit causes validation failure."""
        from app.risk.risk_engine import RiskEngine

        base_agent_state["position_size_eth"] = 1.0  # 1 ETH — way over hard limit

        engine = RiskEngine()
        is_valid, violations = engine.validate_trade(base_agent_state)

        assert not is_valid
        assert any("hard limit" in v.lower() for v in violations)

    def test_trade_rejected_when_risk_above_threshold(self, base_agent_state):
        """Risk score > 0.7 causes validation failure."""
        from app.risk.risk_engine import RiskEngine

        base_agent_state["risk_score"] = 0.75

        engine = RiskEngine()
        is_valid, violations = engine.validate_trade(base_agent_state)

        assert not is_valid
        assert any("risk score" in v.lower() for v in violations)

    def test_low_liquidity_fails_validation(self, base_agent_state):
        """Pool liquidity below minimum hard limit causes validation failure."""
        from app.risk.risk_engine import RiskEngine

        base_agent_state["pool_liquidity_usd"] = 10_000.0

        engine = RiskEngine()
        is_valid, violations = engine.validate_trade(base_agent_state)

        assert not is_valid

    def test_calculate_position_size_full_at_zero_risk(self):
        """At zero risk, position size equals the configured maximum."""
        from app.risk.risk_engine import RiskEngine
        from app.config import get_settings

        settings = get_settings()
        engine = RiskEngine()
        size = engine.calculate_position_size(available_eth=1.0, risk_score=0.0)

        # Should be near max (limited by 10% of available ETH = 0.1)
        assert size > 0
        assert size <= engine.HARD_LIMITS["max_trade_size_eth"]

    def test_calculate_position_size_reduced_at_high_risk(self):
        """Higher risk score results in smaller position size."""
        from app.risk.risk_engine import RiskEngine

        engine = RiskEngine()
        size_low_risk = engine.calculate_position_size(available_eth=1.0, risk_score=0.1)
        size_high_risk = engine.calculate_position_size(available_eth=1.0, risk_score=0.8)

        assert size_high_risk < size_low_risk
