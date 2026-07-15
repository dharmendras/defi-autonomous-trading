"""
Application configuration loaded from environment variables.

All settings are read once at startup via get_settings() singleton.
Validators enforce testnet-only safety guards before the agent starts.
"""

import logging
from functools import lru_cache
from typing import Optional

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Typed configuration backed by environment variables and .env file."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # LLM
    groq_api_key: str = "placeholder_groq_key"
    groq_model: str = "llama-3.3-70b-versatile"

    # Blockchain
    alchemy_rpc_url: str = "https://eth-sepolia.g.alchemy.com/v2/placeholder"

    # Wallet
    agent_wallet_address: str = "0x0000000000000000000000000000000000000000"
    agent_wallet_private_key: str = "0x0000000000000000000000000000000000000000000000000000000000000001"

    # Contract addresses (Sepolia)
    uniswap_v3_router: str = "0x3bFA4769FB09eefC5a80d6E87c3B9C650f7Ae48E"
    uniswap_v3_quoter: str = "0xEd1f6473345F45b75F8179591dd5bA1888cf2FB3"
    weth_sepolia: str = "0xfFf9976782d46CC05630D1f6eBAb18b2324d6B14"
    usdc_sepolia: str = "0x1c7D4B196Cb0C7B01d743Fbc6116a902379C7238"
    uniswap_v3_weth_usdc_pool: str = "0x6Ce0896eAE6D4BD668fDe41BB784548fb8F59b50"
    uniswap_pool_fee: int = 3000

    # Agent configuration
    agent_loop_interval_seconds: int = 60
    max_trade_size_eth: float = 0.001
    max_slippage_percent: float = 0.5
    circuit_breaker_max_losses: int = 3
    circuit_breaker_window_minutes: int = 60

    # Database
    database_url: str = "sqlite+aiosqlite:///./agent_decisions.db"

    # Logging
    log_level: str = "INFO"
    log_file: str = "./logs/agent.log"

    @field_validator("max_trade_size_eth")
    @classmethod
    def validate_trade_size(cls, v: float) -> float:
        """Enforce testnet safety: never allow trades larger than 0.01 ETH."""
        if v > 0.01:
            raise ValueError(
                f"MAX_TRADE_SIZE_ETH={v} exceeds the testnet safety limit of 0.01 ETH. "
                "This guard exists to prevent accidental large trades. Reduce the value."
            )
        return v

    @field_validator("agent_wallet_private_key")
    @classmethod
    def validate_private_key(cls, v: str) -> str:
        """Warn if the private key pattern looks suspicious (e.g., all zeros means unconfigured)."""
        key = v.lstrip("0x")
        if len(key) > 0 and all(c == "0" for c in key):
            logging.warning(
                "AGENT_WALLET_PRIVATE_KEY appears to be the placeholder (all zeros). "
                "Blockchain transactions will fail until a real testnet key is set."
            )
        return v

    @model_validator(mode="after")
    def validate_slippage(self) -> "Settings":
        """Enforce a hard cap on slippage to prevent sandwich attack losses."""
        if self.max_slippage_percent > 1.0:
            raise ValueError(
                f"MAX_SLIPPAGE_PERCENT={self.max_slippage_percent} exceeds the 1.0% hard limit. "
                "Higher slippage increases MEV sandwich attack risk."
            )
        return self


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the application settings singleton (loaded once, cached forever)."""
    return Settings()
