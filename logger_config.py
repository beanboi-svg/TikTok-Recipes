"""Configurable logging setup driven by environment variables (.env)."""

import json
import logging
import os
from datetime import datetime, timezone
from typing import Dict


def parse_bool_env(name: str, default: bool = True) -> bool:
    """Parse boolean environment flags ('true', '1', 'yes', 'on')."""
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def get_logging_settings() -> Dict[str, object]:
    """Return active logging configuration derived from environment variables."""
    level_name = os.environ.get("LOG_LEVEL", "INFO").strip().upper()
    if level_name not in ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"):
        level_name = "INFO"

    fmt = os.environ.get("LOG_FORMAT", "text").strip().lower()
    if fmt not in ("text", "json"):
        fmt = "text"

    return {
        "level": level_name,
        "format": fmt,
        "file": os.environ.get("LOG_FILE", "").strip(),
        "http_requests": parse_bool_env("LOG_HTTP_REQUESTS", True),
        "tiktok_fetch": parse_bool_env("LOG_TIKTOK_FETCH", True),
        "llm": parse_bool_env("LOG_LLM", True),
    }


class JsonLogFormatter(logging.Formatter):
    """Structured JSON lines formatter for cloud log ingestion."""

    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "timestamp": datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False)


def configure_logging() -> Dict[str, object]:
    """Configure root logger handlers and subsystem log levels from env vars."""
    settings = get_logging_settings()
    root = logging.getLogger()
    root.setLevel(getattr(logging, str(settings["level"])))

    # Clear existing handlers so re-configuring in tests or reload stays clean
    for handler in list(root.handlers):
        root.removeHandler(handler)
        handler.close()

    if settings["format"] == "json":
        formatter: logging.Formatter = JsonLogFormatter()
    else:
        formatter = logging.Formatter(
            fmt="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )

    stream_handler = logging.StreamHandler()
    stream_handler.setFormatter(formatter)
    root.addHandler(stream_handler)

    log_file = str(settings["file"])
    if log_file:
        parent = os.path.dirname(os.path.abspath(log_file))
        if parent:
            os.makedirs(parent, exist_ok=True)
        file_handler = logging.FileHandler(log_file, encoding="utf-8")
        file_handler.setFormatter(formatter)
        root.addHandler(file_handler)

    logging.getLogger("http").setLevel(
        logging.NOTSET if settings["http_requests"] else logging.WARNING
    )
    logging.getLogger("tiktok").setLevel(
        logging.NOTSET if settings["tiktok_fetch"] else logging.WARNING
    )
    logging.getLogger("llm").setLevel(
        logging.NOTSET if settings["llm"] else logging.WARNING
    )

    return settings
