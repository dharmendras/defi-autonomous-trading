"""
Tests for blockchain layer: Web3Client and GasEstimator.

Uses mock Web3 provider to avoid requiring a real Sepolia RPC endpoint.
"""

import pytest
from unittest.mock import MagicMock, patch


class TestWeb3Client:
    """Tests for app.blockchain.web3_client.Web3Client."""

    def test_web3_client_reports_connected_with_mock(self):
        """Web3Client is_connected() returns True when mock provider is connected."""
        with patch("app.blockchain.web3_client.Web3") as MockWeb3:
            mock_w3 = MagicMock()
            mock_w3.is_connected.return_value = True
            mock_w3.eth.chain_id = 11155111  # Sepolia chain ID
            mock_w3.middleware_onion = MagicMock()
            MockWeb3.return_value = mock_w3
            MockWeb3.HTTPProvider.return_value = MagicMock()

            from app.blockchain.web3_client import Web3Client
            client = Web3Client()

        assert client.is_connected() is True

    def test_web3_client_get_balance_converts_to_ether(self):
        """get_balance() returns ETH float, not Wei int."""
        with patch("app.blockchain.web3_client.Web3") as MockWeb3:
            mock_w3 = MagicMock()
            mock_w3.is_connected.return_value = True
            mock_w3.eth.chain_id = 11155111
            mock_w3.middleware_onion = MagicMock()
            mock_w3.eth.get_balance.return_value = 50_000_000_000_000_000  # 0.05 ETH in wei
            mock_w3.from_wei.return_value = 0.05
            mock_w3.to_checksum_address.return_value = "0x1234"
            MockWeb3.return_value = mock_w3
            MockWeb3.HTTPProvider.return_value = MagicMock()

            from app.blockchain.web3_client import Web3Client
            client = Web3Client()
            balance = client.get_balance("0x1234")

        assert balance == 0.05

    def test_web3_client_connection_failure_raises(self):
        """Web3Client raises ConnectionError after retries are exhausted."""
        with patch("app.blockchain.web3_client.Web3") as MockWeb3:
            mock_w3 = MagicMock()
            mock_w3.is_connected.return_value = False
            mock_w3.middleware_onion = MagicMock()
            MockWeb3.return_value = mock_w3
            MockWeb3.HTTPProvider.return_value = MagicMock()

            with patch("app.blockchain.web3_client.time.sleep"):
                from app.blockchain.web3_client import Web3Client
                with pytest.raises(ConnectionError):
                    Web3Client()


class TestGasEstimator:
    """Tests for app.blockchain.gas_estimator.GasEstimator."""

    def test_estimate_trade_cost_returns_positive_float(self):
        """Gas cost estimate is always a positive float."""
        from app.blockchain.gas_estimator import GasEstimator

        estimator = GasEstimator(web3_client=None)  # No web3 — uses mock 3 gwei
        cost = estimator.estimate_trade_cost_eth()

        assert isinstance(cost, float)
        assert cost > 0

    def test_trade_profitable_when_size_10x_gas(self):
        """Trade is profitable when size is >= 10x the gas cost."""
        from app.blockchain.gas_estimator import GasEstimator

        estimator = GasEstimator()
        result = estimator.is_trade_profitable(trade_size_eth=0.01, gas_cost_eth=0.0005)

        assert result is True  # 0.01 / 0.0005 = 20x >= 10x

    def test_trade_unprofitable_when_gas_dominates(self):
        """Trade is rejected when size is < 10x the gas cost."""
        from app.blockchain.gas_estimator import GasEstimator

        estimator = GasEstimator()
        result = estimator.is_trade_profitable(trade_size_eth=0.001, gas_cost_eth=0.0005)

        assert result is False  # 0.001 / 0.0005 = 2x < 10x

    def test_recommended_gas_price_includes_buffer(self):
        """Recommended gas price is higher than base price (10% buffer applied)."""
        from app.blockchain.gas_estimator import GasEstimator

        mock_web3 = MagicMock()
        mock_web3.is_connected.return_value = True
        mock_web3.get_gas_price.return_value = 3.0  # 3 gwei

        estimator = GasEstimator(web3_client=mock_web3)
        recommended = estimator.get_recommended_gas_price()

        # Should be 3 gwei + 10% = 3.3 gwei = 3_300_000_000 wei
        base_wei = int(3.0 * 1e9)
        expected = int(base_wei * 1.10)
        assert recommended == expected

    def test_gas_estimator_falls_back_when_rpc_unavailable(self):
        """GasEstimator uses 3 gwei default when web3 client is None."""
        from app.blockchain.gas_estimator import GasEstimator

        estimator = GasEstimator(web3_client=None)
        price = estimator.get_recommended_gas_price()

        # Should be 3 gwei default + 10% buffer
        expected = int(3 * 1e9 * 1.10)
        assert price == expected
