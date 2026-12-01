import logging
import re
from typing import Any

_SENSITIVE_QUERY_PATTERN = re.compile(
    r"([?&](?:ticket|token|access_token|password|secret)=)[^&\s\"']+",
    re.IGNORECASE,
)


def redact_sensitive_query_params(value: str) -> str:
    """Redact sensitive query parameter values (such as WS tickets and tokens) from log text."""
    if not value or "=" not in value:
        return value
    return _SENSITIVE_QUERY_PATTERN.sub(r"\1[REDACTED]", value)


class SensitiveQueryParamFilter(logging.Filter):
    """Logging filter that strips raw ticket/token query values from msg and Uvicorn/httpx args."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = redact_sensitive_query_params(record.msg)
        if isinstance(record.args, tuple):
            record.args = tuple(
                redact_sensitive_query_params(arg) if isinstance(arg, str) else arg
                for arg in record.args
            )
        elif isinstance(record.args, dict):
            record.args = {
                k: redact_sensitive_query_params(v) if isinstance(v, str) else v
                for k, v in record.args.items()
            }
        return True


def _attach_filter_idempotent(target: Any, log_filter: logging.Filter) -> None:
    if not any(isinstance(f, SensitiveQueryParamFilter) for f in getattr(target, "filters", [])):
        target.addFilter(log_filter)


def install_sensitive_log_filters() -> None:
    """Attach SensitiveQueryParamFilter to root, Uvicorn, httpx, and SERN loggers/handlers."""
    log_filter = SensitiveQueryParamFilter()
    logger_names = ("", "uvicorn", "uvicorn.access", "uvicorn.error", "sern", "httpx")
    for name in logger_names:
        lg = logging.getLogger(name)
        _attach_filter_idempotent(lg, log_filter)
        for handler in lg.handlers:
            _attach_filter_idempotent(handler, log_filter)
