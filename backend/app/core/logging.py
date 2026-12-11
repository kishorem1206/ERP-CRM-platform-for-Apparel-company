import logging
import sys

import structlog
from app.core.config import settings


def configure_logging() -> None:
    shared_processors = [
        structlog.contextvars.merge_contextvars,
        structlog.stdlib.add_logger_name,
        structlog.stdlib.add_log_level,
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.processors.StackInfoRenderer(),
    ]

    if settings.is_development:
        processors = shared_processors + [
            structlog.dev.ConsoleRenderer()
        ]
    else:
        processors = shared_processors + [
            structlog.processors.dict_tracebacks,
            structlog.processors.JSONRenderer(),
        ]

    structlog.configure(
        processors=processors,
        wrapper_class=structlog.stdlib.BoundLogger,
        context_class=dict,
        logger_factory=structlog.stdlib.LoggerFactory(),
        cache_logger_on_first_use=True,
    )

    logging.basicConfig(
        format="%(message)s",
        stream=sys.stdout,
        level=logging.DEBUG if settings.is_development else logging.INFO,
    )


logger = structlog.get_logger()


def bind_request_owner(**ids) -> None:
    """Record who a request belongs to (company_id + user_id, or
    platform_admin_id) on every log line it writes and, when Sentry is on, on
    its error reports, so one tenant's problems can be traced."""
    values = {k: str(v) for k, v in ids.items() if v is not None}
    if not values:
        return
    structlog.contextvars.bind_contextvars(**values)
    try:
        import sentry_sdk
        for k, v in values.items():
            sentry_sdk.set_tag(k, v)
    except Exception:  # Sentry is optional
        pass
