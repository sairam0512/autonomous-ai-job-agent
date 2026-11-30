"""Structured daily rotating logger with colorized console output."""

from __future__ import annotations

import logging
from logging.handlers import TimedRotatingFileHandler
from pathlib import Path
from typing import Optional

from config import settings

try:
    import colorlog  # type: ignore

    HAS_COLORLOG = True
except ImportError:
    HAS_COLORLOG = False

_INITIALIZED = False


def setup_logging(log_dir: Optional[Path] = None, level: int = logging.INFO) -> logging.Logger:
    """Configure root logger with daily rotating file handler and colorized console output."""
    global _INITIALIZED
    target_dir = Path(log_dir) if log_dir else settings.log_dir
    target_dir.mkdir(parents=True, exist_ok=True)
    log_file = target_dir / "job_agent.log"

    root_logger = logging.getLogger("job_agent")
    if _INITIALIZED and root_logger.handlers:
        return root_logger

    root_logger.setLevel(level)
    root_logger.propagate = False
    root_logger.handlers.clear()

    # Daily rotating file handler (rotates at midnight, keeps 30 days)
    file_handler = TimedRotatingFileHandler(
        filename=str(log_file),
        when="midnight",
        interval=1,
        backupCount=30,
        encoding="utf-8",
    )
    file_handler.suffix = "%Y-%m-%d"
    file_formatter = logging.Formatter(
        fmt="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    file_handler.setFormatter(file_formatter)
    root_logger.addHandler(file_handler)

    # Console handler (colorized if colorlog is installed)
    console_handler = logging.StreamHandler()
    if HAS_COLORLOG:
        console_formatter = colorlog.ColoredFormatter(
            fmt="%(log_color)s%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
            datefmt="%H:%M:%S",
            log_colors={
                "DEBUG": "cyan",
                "INFO": "green",
                "WARNING": "yellow",
                "ERROR": "red",
                "CRITICAL": "bold_red",
            },
        )
    else:
        console_formatter = logging.Formatter(
            fmt="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
            datefmt="%H:%M:%S",
        )
    console_handler.setFormatter(console_formatter)
    root_logger.addHandler(console_handler)

    _INITIALIZED = True
    return root_logger


def get_logger(name: str) -> logging.Logger:
    """Return a child logger under the `job_agent` namespace."""
    setup_logging()
    if name.startswith("job_agent"):
        return logging.getLogger(name)
    return logging.getLogger(f"job_agent.{name}")
