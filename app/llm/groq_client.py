"""
Groq API client wrapper for LLaMA 3 70B inference.

Uses langchain-groq for the actual API call. Handles:
- Temperature and token limit configuration
- Request timeout with retry
- Returning raw text for the decision parser to handle
"""

import logging

from langchain_groq import ChatGroq
from langchain_core.messages import HumanMessage, SystemMessage

from app.config import get_settings

logger = logging.getLogger(__name__)
settings = get_settings()

_DEFAULT_TEMPERATURE = 0.1   # Low temperature for consistent, focused decisions
_DEFAULT_MAX_TOKENS = 512    # Decisions are short; cap tokens to avoid drift
_DEFAULT_TIMEOUT = 30        # Seconds before Groq request times out


class GroqClient:
    """Thin wrapper around langchain-groq for structured LLM completions."""

    def __init__(
        self,
        temperature: float = _DEFAULT_TEMPERATURE,
        max_tokens: int = _DEFAULT_MAX_TOKENS,
        timeout: int = _DEFAULT_TIMEOUT,
    ) -> None:
        """
        Initialize the Groq LLM client with LLaMA 3 70B model.

        Args:
            temperature: Sampling temperature (0.0 = deterministic, 1.0 = creative).
            max_tokens: Maximum tokens in the completion.
            timeout: Request timeout in seconds.
        """
        self._llm = ChatGroq(
            model=settings.groq_model,
            api_key=settings.groq_api_key,
            temperature=temperature,
            max_tokens=max_tokens,
            timeout=timeout,
        )

    def complete(self, system_prompt: str, user_prompt: str) -> str:
        """
        Send a chat completion request to Groq and return the response text.

        Args:
            system_prompt: Instructions defining the agent's role and output format.
            user_prompt: The current market context and question for the LLM.

        Returns:
            Raw response text from the model (may need JSON parsing by caller).

        Raises:
            Exception: On API errors, timeouts, or rate limit exceeded.
        """
        messages = [
            SystemMessage(content=system_prompt),
            HumanMessage(content=user_prompt),
        ]

        logger.debug(
            "Groq request: model=%s, temp=%.1f, max_tokens=%d",
            settings.groq_model,
            _DEFAULT_TEMPERATURE,
            _DEFAULT_MAX_TOKENS,
        )

        response = self._llm.invoke(messages)
        content = response.content

        logger.debug("Groq response (%d chars): %s...", len(content), content[:100])
        return content
