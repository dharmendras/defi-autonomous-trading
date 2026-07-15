"""
Structured JSON logger configuration for the agent.

Sets up root logger with:
- Console handler (human-readable with Rich formatting)
- File handler (JSON-structured for log aggregation tools)

Call configure_logging() once at startup from main.py.
"""

import json
import logging
import logging.handlers
import os
from datetime import datetime, timezone
from pathlib import Path

from app.config import get_settings

settings = get_settings()


class JsonFormatter(logging.Formatter):
    """Formats log records as single-line JSON for structured log ingestion."""

    def format(self, record: logging.LogRecord) -> str:
        """
        Serialize the log record to a JSON string.

        Args:
            record: Standard Python LogRecord.

        Returns:
            JSON string with timestamp, level, logger, message, and extras.
        """
        log_obj = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        if record.exc_info:
            log_obj["exc"] = self.formatException(record.exc_info)
        return json.dumps(log_obj)


def configure_logging() -> None:
    """
    Configure root logger with console and rotating file handlers.

    Log level is read from settings (LOG_LEVEL env var).
    Log file path is read from settings (LOG_FILE env var).
    File is rotated at 10MB, keeping 5 backups.
    """
    log_level = getattr(logging, settings.log_level.upper(), logging.INFO)

    root = logging.getLogger()
    root.setLevel(log_level)

    # Console handler — plain text for readability
    if not any(isinstance(h, logging.StreamHandler) for h in root.handlers):
        console_handler = logging.StreamHandler()
        console_handler.setLevel(log_level)
        console_formatter = logging.Formatter(
            "%(asctime)s [%(levelname)s] %(name)s: %(message)s",
            datefmt="%H:%M:%S",
        )
        console_handler.setFormatter(console_formatter)
        root.addHandler(console_handler)

    # File handler — JSON-structured for aggregation
    log_path = Path(settings.log_file)
    log_path.parent.mkdir(parents=True, exist_ok=True)

    file_handler = logging.handlers.RotatingFileHandler(
        log_path,
        maxBytes=10 * 1024 * 1024,  # 10MB
        backupCount=5,
        encoding="utf-8",
    )
    file_handler.setLevel(log_level)
    file_handler.setFormatter(JsonFormatter())
    root.addHandler(file_handler)

    # Silence noisy third-party loggers
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    logging.getLogger("web3").setLevel(logging.WARNING)
    logging.getLogger("urllib3").setLevel(logging.WARNING)
    logging.getLogger("sqlalchemy").setLevel(logging.WARNING)
