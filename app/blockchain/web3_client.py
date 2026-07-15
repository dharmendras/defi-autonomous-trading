"""
Web3.py Sepolia client with retry logic and wallet management.

All blockchain interactions go through this class. It handles:
- Connection to Sepolia via Alchemy RPC with 3-retry exponential backoff
- Wallet management (sign + send transactions)
- Balance and gas price queries
- Transaction receipt waiting with configurable timeout
"""

import logging
import time

from web3 import Web3
from web3.exceptions import TransactionNotFound
from web3.middleware import geth_poa_middleware

from app.config import get_settings

logger = logging.getLogger(__name__)
settings = get_settings()

_MAX_RETRIES = 3
_RETRY_BACKOFF_SECONDS = 2


class Web3Client:
    """
    Singleton-style Web3.py wrapper for Sepolia testnet.

    Automatically retries failed connections and RPC calls. All exceptions
    from blockchain calls bubble up to callers so the agent can log them
    and fall back gracefully.
    """

    def __init__(self) -> None:
        """Connect to Sepolia via Alchemy RPC with retry logic."""
        self._w3 = self._connect_with_retry()

    def _connect_with_retry(self) -> Web3:
        """
        Attempt to connect to the Sepolia RPC endpoint, retrying on failure.

        Raises:
            ConnectionError: if all retry attempts are exhausted.
        """
        for attempt in range(1, _MAX_RETRIES + 1):
            try:
                w3 = Web3(Web3.HTTPProvider(settings.alchemy_rpc_url))
                # Inject PoA middleware for Sepolia (clique consensus)
                w3.middleware_onion.inject(geth_poa_middleware, layer=0)

                if w3.is_connected():
                    chain_id = w3.eth.chain_id
                    logger.info(
                        "Web3 connected to Sepolia (chain_id=%d) via Alchemy", chain_id
                    )
                    return w3
                else:
                    raise ConnectionError("Web3 provider reports disconnected")

            except Exception as exc:
                if attempt < _MAX_RETRIES:
                    wait = _RETRY_BACKOFF_SECONDS ** attempt
                    logger.warning(
                        "Web3 connection attempt %d/%d failed (%s) — retrying in %ds",
                        attempt, _MAX_RETRIES, exc, wait,
                    )
                    time.sleep(wait)
                else:
                    raise ConnectionError(
                        f"Web3 connection failed after {_MAX_RETRIES} attempts: {exc}"
                    ) from exc

    def get_web3(self) -> Web3:
        """Return the underlying Web3 instance for direct contract calls."""
        return self._w3

    def is_connected(self) -> bool:
        """Return True if the RPC connection is currently active."""
        try:
            return self._w3.is_connected()
        except Exception:
            return False

    def get_balance(self, address: str) -> float:
        """
        Return the ETH balance of an address in ether (float).

        Args:
            address: Ethereum address (checksummed or lowercase).

        Returns:
            Balance in ether as a float.
        """
        checksum_addr = self._w3.to_checksum_address(address)
        balance_wei = self._w3.eth.get_balance(checksum_addr)
        return float(self._w3.from_wei(balance_wei, "ether"))

    def get_gas_price(self) -> float:
        """
        Return the current network gas price in Gwei.

        Returns:
            Gas price as a float in Gwei.
        """
        gas_price_wei = self._w3.eth.gas_price
        return float(self._w3.from_wei(gas_price_wei, "gwei"))

    def get_block_number(self) -> int:
        """Return the current Sepolia block number."""
        return self._w3.eth.block_number

    def send_transaction(self, tx: dict) -> str:
        """
        Sign a transaction with the agent wallet and broadcast it.

        Args:
            tx: Transaction dict (to, value, gas, gasPrice, nonce, data).

        Returns:
            Transaction hash as a hex string.

        Raises:
            ValueError: if the transaction cannot be signed or sent.
        """
        signed = self._sign_transaction(tx)
        tx_hash = self._w3.eth.send_raw_transaction(signed.raw_transaction)
        return self._w3.to_hex(tx_hash)

    def wait_for_receipt(self, tx_hash: str, timeout: int = 120) -> dict:
        """
        Poll for a transaction receipt with a configurable timeout.

        Args:
            tx_hash: Transaction hash to wait for.
            timeout: Maximum seconds to wait (default 120).

        Returns:
            Transaction receipt as a dict.

        Raises:
            TimeoutError: if the receipt is not available within timeout.
        """
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                receipt = self._w3.eth.get_transaction_receipt(tx_hash)
                if receipt is not None:
                    return dict(receipt)
            except TransactionNotFound:
                pass
            time.sleep(3)

        raise TimeoutError(
            f"Transaction {tx_hash} not mined within {timeout} seconds"
        )

    def _sign_transaction(self, tx: dict) -> object:
        """
        Sign a transaction dict with the agent wallet private key.

        Args:
            tx: Unsigned transaction dictionary.

        Returns:
            Signed transaction object ready for broadcast.
        """
        private_key = settings.agent_wallet_private_key
        if not private_key.startswith("0x"):
            private_key = "0x" + private_key

        return self._w3.eth.account.sign_transaction(tx, private_key=private_key)
