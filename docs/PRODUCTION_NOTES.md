# Production Notes — What Changes Before Mainnet

This document covers what would need to change to take this system from Sepolia POC to mainnet production.

## Configuration Changes (Simple)

These are `.env` changes only:
- `ALCHEMY_RPC_URL` → mainnet endpoint
- Contract addresses → mainnet Uniswap V3 (same ABIs, different addresses)
- `MAX_TRADE_SIZE_ETH` → appropriate for actual capital (e.g. 0.1-1.0 ETH)
- `AGENT_LOOP_INTERVAL_SECONDS` → potentially lower (30s or 15s for faster markets)

## Code Changes Required (Non-Trivial)

**1. Private mempool (Flashbots)**
Replace `web3.eth.send_raw_transaction()` with Flashbots bundle submission. This prevents front-running and sandwich attacks. Required for any publicly visible execution.

```python
# Current (public mempool — visible to MEV bots):
tx_hash = self._w3.eth.send_raw_transaction(signed.raw_transaction)

# Production (private Flashbots bundle):
bundle = flashbots.send_bundle([{"signed_transaction": signed.raw_transaction}], ...)
```

**2. Real-time price oracle (Chainlink)**
The subgraph has latency. For execution decisions, use Chainlink on-chain price feeds which update on every heartbeat or when price deviates by 0.5%.

**3. Token approval management**
On mainnet, approve only the exact amount needed per swap (not max uint256) to minimize exposure if the router contract is compromised. Re-approve per trade.

**4. Slippage protection via `sqrtPriceLimitX96`**
Set `sqrtPriceLimitX96` to bound acceptable price movement during execution. If a sandwich attack has already moved price beyond our limit, the transaction reverts rather than executing at the manipulated price.

**5. Transaction simulation**
Before broadcasting, call `eth_call` with the same transaction to simulate the outcome. If the simulation fails, do not submit. This prevents spending gas on transactions that will fail.

## Infrastructure Changes

**Database:** SQLite → PostgreSQL. Supports concurrent connections, row-level locking, and replication. Connection pooling via pgBouncer.

**Job queue:** APScheduler (in-process) → Celery + Redis. Background workers can be scaled horizontally. Dead letter queue for failed cycles. Task result tracking.

**Monitoring:** Prometheus metrics emitted from each node. Grafana dashboards for latency, decision distribution, and gas spend. PagerDuty alerts on circuit breaker activation.

**Secrets management:** Private keys → HashiCorp Vault or AWS Secrets Manager. Never in `.env` files on production servers.

**Wallet security:** Use a hot/cold wallet split. Hot wallet (agent execution) holds only what it needs for 24 hours. Cold wallet holds the treasury. Automatic replenishment from cold to hot via a separate scheduled job.

## Risk Escalation for Production

The current circuit breaker is simple: 3 failures in 60 minutes. Production needs tiered escalation:

- **Level 1 (3 failures / 60 min):** Pause trading, send Slack alert
- **Level 2 (10 failures / 4 hours):** Halt all strategies, require manual restart
- **Level 3 (20 failures / 24 hours):** Emergency shutdown, drain hot wallet to cold

Each level requires a different number of approvals to reset (1, 2, 3 respectively).

## What Does NOT Change

The LangGraph state machine, node architecture, risk engine logic, and database schema all work identically on mainnet. The decision to test on Sepolia first was not a shortcut — it validated the entire execution path under real network conditions. Testnet transactions go through the same Uniswap V3 ABI, the same Web3.py call stack, and the same gas mechanics.
