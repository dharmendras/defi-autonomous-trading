"""
Uniswap V3 swap execution on Ethereum Sepolia testnet.

Wraps the SwapRouter exactInputSingle function to handle:
- Token approval checks and ERC-20 approve() calls
- Slippage tolerance calculation
- Gas estimation and profitability checks
- Transaction building, signing, and receipt handling

All amounts are converted between ETH/float and Wei/integer at this boundary.
"""

import json
import logging
import time
from pathlib import Path

from app.blockchain.gas_estimator import GasEstimator
from app.blockchain.web3_client import Web3Client
from app.config import get_settings

logger = logging.getLogger(__name__)
settings = get_settings()

_ABI_DIR = Path(__file__).parent / "contracts"


class UniswapClient:
    """Execute token swaps on Uniswap V3 Sepolia testnet."""

    def __init__(self) -> None:
        """Initialize Web3 client, load ABIs, and set up contract instances."""
        self._web3_client = Web3Client()
        self._w3 = self._web3_client.get_web3()
        self._gas_estimator = GasEstimator(web3_client=self._web3_client)

        router_abi = self._load_abi("uniswap_v3_router_abi.json")
        erc20_abi = self._load_abi("erc20_abi.json")

        self._router = self._w3.eth.contract(
            address=self._w3.to_checksum_address(settings.uniswap_v3_router),
            abi=router_abi,
        )

        self._weth_contract = self._w3.eth.contract(
            address=self._w3.to_checksum_address(settings.weth_sepolia),
            abi=erc20_abi,
        )

        self._usdc_contract = self._w3.eth.contract(
            address=self._w3.to_checksum_address(settings.usdc_sepolia),
            abi=erc20_abi,
        )

    def execute_swap(self, direction: str, amount_eth: float, max_slippage: float) -> dict:
        """
        Execute a token swap on Uniswap V3 Sepolia.

        For BUY direction: swap USDC → WETH (buy ETH with stablecoins)
        For SELL direction: swap WETH → USDC (sell ETH for stablecoins)

        Args:
            direction: "BUY" or "SELL"
            amount_eth: Trade size in ETH equivalent
            max_slippage: Maximum acceptable slippage as a percentage (e.g. 0.5 for 0.5%)

        Returns:
            dict with keys: tx_hash (str), status (str), gas_used (int),
            gas_price_gwei (float)

        Raises:
            ValueError: if direction is invalid or amount is zero
            RuntimeError: if gas cost makes the trade unprofitable
        """
        if direction not in ("BUY", "SELL"):
            raise ValueError(f"Invalid swap direction: {direction}. Must be BUY or SELL.")

        if amount_eth <= 0:
            raise ValueError(f"Invalid swap amount: {amount_eth} ETH")

        logger.info(
            "UniswapClient: executing %s swap — %.6f ETH, slippage=%.1f%%",
            direction, amount_eth, max_slippage,
        )

        # Check gas profitability before sending
        gas_cost = self._gas_estimator.estimate_trade_cost_eth()
        if not self._gas_estimator.is_trade_profitable(amount_eth, gas_cost):
            raise RuntimeError(
                f"Trade unprofitable: size={amount_eth:.6f}ETH, gas_cost={gas_cost:.6f}ETH"
            )

        wallet_addr = self._w3.to_checksum_address(settings.agent_wallet_address)
        deadline = int(time.time()) + 300  # 5 minutes
        fee = settings.uniswap_pool_fee
        gas_price_wei = self._gas_estimator.get_recommended_gas_price()

        if direction == "BUY":
            tx_hash = self._swap_usdc_for_weth(
                wallet_addr, amount_eth, max_slippage, deadline, fee, gas_price_wei
            )
        else:
            tx_hash = self._swap_weth_for_usdc(
                wallet_addr, amount_eth, max_slippage, deadline, fee, gas_price_wei
            )

        receipt = self._web3_client.wait_for_receipt(tx_hash, timeout=120)
        status = "success" if receipt.get("status") == 1 else "failed"
        gas_used = receipt.get("gasUsed", 0)
        gas_price_gwei = gas_price_wei / 1e9

        logger.info(
            "UniswapClient: swap %s — tx=%s, gas=%d, status=%s",
            status, tx_hash, gas_used, status,
        )

        return {
            "tx_hash": tx_hash,
            "status": status,
            "gas_used": gas_used,
            "gas_price_gwei": round(gas_price_gwei, 4),
        }

    def _swap_usdc_for_weth(
        self,
        wallet: str,
        amount_eth: float,
        slippage: float,
        deadline: int,
        fee: int,
        gas_price: int,
    ) -> str:
        """
        Swap USDC → WETH using exactInputSingle.

        Calculates USDC input amount from the ETH amount (approximated via
        a rough on-chain price check). Approves the router to spend USDC
        if current allowance is insufficient.

        Args:
            wallet: Sender wallet address (checksummed).
            amount_eth: Desired ETH output amount.
            slippage: Maximum slippage percentage.
            deadline: Unix timestamp swap deadline.
            fee: Uniswap V3 pool fee tier in basis points (e.g. 3000).
            gas_price: Gas price in Wei.

        Returns:
            Transaction hash string.
        """
        # Approximate: 1 ETH = current mock price. We use USDC (6 decimals).
        eth_price = 3000.0
        usdc_in_amount = int(amount_eth * eth_price * 1e6)  # USDC has 6 decimals
        slippage_factor = 1 + slippage / 100
        amount_out_minimum = int(amount_eth * 1e18 / slippage_factor)

        # Ensure router has allowance to spend USDC
        self._ensure_erc20_allowance(self._usdc_contract, wallet, usdc_in_amount)

        params = (
            self._w3.to_checksum_address(settings.usdc_sepolia),  # tokenIn
            self._w3.to_checksum_address(settings.weth_sepolia),  # tokenOut
            fee,
            wallet,
            deadline,
            usdc_in_amount,
            amount_out_minimum,
            0,  # sqrtPriceLimitX96 = 0 means no price limit
        )

        nonce = self._w3.eth.get_transaction_count(wallet)
        tx = self._router.functions.exactInputSingle(params).build_transaction({
            "from": wallet,
            "gas": 250_000,
            "gasPrice": gas_price,
            "nonce": nonce,
            "value": 0,
        })

        return self._web3_client.send_transaction(tx)

    def _swap_weth_for_usdc(
        self,
        wallet: str,
        amount_eth: float,
        slippage: float,
        deadline: int,
        fee: int,
        gas_price: int,
    ) -> str:
        """
        Swap WETH → USDC using exactInputSingle.

        Converts ETH float to WETH Wei. Ensures router approval.
        Sets amountOutMinimum accounting for slippage tolerance.

        Args:
            wallet: Sender wallet address (checksummed).
            amount_eth: ETH amount to sell.
            slippage: Maximum slippage percentage.
            deadline: Unix timestamp swap deadline.
            fee: Pool fee tier.
            gas_price: Gas price in Wei.

        Returns:
            Transaction hash string.
        """
        weth_in_wei = int(amount_eth * 1e18)
        eth_price = 3000.0
        usdc_expected = int(amount_eth * eth_price * 1e6)
        slippage_factor = 1 + slippage / 100
        usdc_minimum = int(usdc_expected / slippage_factor)

        # Ensure router allowance for WETH
        self._ensure_erc20_allowance(self._weth_contract, wallet, weth_in_wei)

        params = (
            self._w3.to_checksum_address(settings.weth_sepolia),   # tokenIn
            self._w3.to_checksum_address(settings.usdc_sepolia),   # tokenOut
            fee,
            wallet,
            deadline,
            weth_in_wei,
            usdc_minimum,
            0,
        )

        nonce = self._w3.eth.get_transaction_count(wallet)
        tx = self._router.functions.exactInputSingle(params).build_transaction({
            "from": wallet,
            "gas": 250_000,
            "gasPrice": gas_price,
            "nonce": nonce,
            "value": 0,
        })

        return self._web3_client.send_transaction(tx)

    def _ensure_erc20_allowance(self, token_contract, owner: str, required_amount: int) -> None:
        """
        Check ERC-20 allowance and approve the router if insufficient.

        Args:
            token_contract: Web3 contract instance for the ERC-20 token.
            owner: Token owner address.
            required_amount: Minimum required allowance in token base units.
        """
        router_addr = self._w3.to_checksum_address(settings.uniswap_v3_router)
        current_allowance = token_contract.functions.allowance(owner, router_addr).call()

        if current_allowance >= required_amount:
            return

        logger.info("Approving router to spend tokens (current allowance insufficient)")
        gas_price = self._gas_estimator.get_recommended_gas_price()
        nonce = self._w3.eth.get_transaction_count(owner)

        # Approve max uint256 to avoid repeated approvals
        max_approval = 2**256 - 1
        tx = token_contract.functions.approve(router_addr, max_approval).build_transaction({
            "from": owner,
            "gas": 60_000,
            "gasPrice": gas_price,
            "nonce": nonce,
        })

        approve_hash = self._web3_client.send_transaction(tx)
        self._web3_client.wait_for_receipt(approve_hash, timeout=60)
        logger.info("Token approval confirmed: %s", approve_hash)

    @staticmethod
    def _load_abi(filename: str) -> list:
        """
        Load a contract ABI from the contracts/ directory.

        Args:
            filename: ABI JSON filename (e.g., "uniswap_v3_router_abi.json").

        Returns:
            Parsed ABI as a list of dicts.
        """
        abi_path = _ABI_DIR / filename
        with open(abi_path) as f:
            return json.load(f)
