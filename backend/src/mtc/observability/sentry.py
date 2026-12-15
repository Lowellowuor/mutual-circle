"""Error reports to Sentry, without personal data.

Used by the API (mtc.main) and the worker (scripts/run_worker.py), only when
SENTRY_DSN is set. Unhandled errors and ERROR logs are sent.
Sentry is an outside service, so reports never carry request bodies, headers,
query strings, local variables or breadcrumbs: those hold phone numbers, codes,
PINs and sign-in tokens. Numbers, tokens and email addresses are also removed
from error messages.
"""

import logging
import re
from typing import Any

from mtc.config import settings

_PRIVATE = re.compile(
    r"\S+@\S+"  # email addresses, and passwords in URLs
    r"|\b[0-9a-fA-F]{16,}\b"  # tokens and hashes
    r"|\+?\d{4,}"  # phones, codes, PINs, meter numbers
)


def _clean(text: object) -> str:
    # PostgreSQL's DETAIL line repeats the values of the row.
    return _PRIVATE.sub("[removed]", str(text).split("\nDETAIL:", 1)[0])


def scrub(event: Any, _hint: Any = None) -> Any:
    """Keep what is needed to find the bug, and nothing about the person."""
    for key in ("user", "extra", "breadcrumbs"):
        event.pop(key, None)
    if request := event.pop("request", None):
        url = str(request.get("url") or "").split("?", 1)[0]
        event["request"] = {"method": request.get("method"), "url": url}
    for exc in (event.get("exception") or {}).get("values") or []:
        exc["value"] = _clean(exc.get("value") or "")
    if log := event.get("logentry"):
        # Newer SDKs send the text as "formatted" and the template as "message".
        event["logentry"] = {
            k: _clean(log[k]) for k in ("message", "formatted") if log.get(k)
        }
    return event


def start_if_configured(logger: logging.Logger) -> None:
    """Turn on error reports if SENTRY_DSN is set. Never stops the program."""
    dsn = settings.sentry_dsn.strip()
    if not dsn:
        return
    try:
        start_sentry(dsn, settings.environment)
    except Exception as exc:
        # The type only: the message can repeat part of the DSN.
        logger.warning(
            "SENTRY_DSN is set but Sentry could not start (%s). Errors are NOT being "
            "reported to Sentry, only written to this log. Check that the DSN is "
            "correct and that sentry-sdk is installed.",
            type(exc).__name__,
        )
    else:
        logger.info("Sentry error reports are on")


def start_sentry(dsn: str, environment: str, **options: Any) -> None:
    """Start Sentry. Raises if the DSN is not valid or the package is missing."""
    import sentry_sdk

    sentry_sdk.init(
        dsn=dsn,
        environment=environment,
        before_send=scrub,
        include_local_variables=False,
        max_request_body_size="never",
        max_breadcrumbs=0,
        auto_session_tracking=False,
        # No tracing headers on calls to Paystack, Africa's Talking or Twilio.
        trace_propagation_targets=[],
        **options,
    )
