# ADR-002: Testnet-Only Architecture

**Status:** Accepted  
**Date:** 2025-01-15  
**Deciders:** Dharmendra Singh Baghel

---

## Context

This is a public POC demonstrating autonomous DeFi execution. Options for deployment:

**Option A: Mainnet with tiny amounts** (~0.0001 ETH trades, essentially dust)  
**Option B: Sepolia testnet with free test ETH**

---

## Decision

**Sepolia testnet only, with architectural guards preventing mainnet use.**

The Pydantic validator in `config.py` enforces `MAX_TRADE_SIZE_ETH <= 0.01`. The default Alchemy URL points to Sepolia. The contract addresses are Sepolia-specific.

---

## Rationale

**1. A public POC must be zero-financial-risk to clone and run.**
Anyone can fork this repository. If mainnet configuration were possible by default, a user who misunderstands the setup could run it with a real wallet. They would lose gas at minimum, and potentially trade with real funds.

**2. Testnet demonstrates the full architecture.**
Uniswap V3 is deployed on Sepolia with the same ABI as mainnet. `exactInputSingle` works identically. Gas mechanics are identical (Sepolia uses the same EIP-1559 base fee + priority fee model). The only difference is token value.

**3. Production migration is a configuration change, not a code change.**
Updating to mainnet requires:
- `ALCHEMY_RPC_URL` → mainnet endpoint
- Contract addresses → mainnet addresses
- Remove/raise `MAX_TRADE_SIZE_ETH` validator limit
- Add Flashbots for MEV protection

The LangGraph state machine, risk engine, and database schema do not change. This means the POC genuinely validates the production architecture, not a simplified version.

**4. Portfolio reviewers can verify the system without sending money.**
The repository can be shared, cloned, and run by anyone evaluating the architecture. The evaluator does not need to trust that I won't accidentally drain their wallet — testnet-only makes that trust unnecessary.

---

## Consequences

**Accepted costs:**
- Cannot demonstrate real P&L on mainnet in this POC
- Free Alchemy testnet RPC has lower reliability than paid mainnet RPC
- Test ETH requires visiting a faucet (sepoliafaucet.com) — minor friction

**Migration path documented in:** `docs/PRODUCTION_NOTES.md`
