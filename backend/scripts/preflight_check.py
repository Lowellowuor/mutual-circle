"""Phase P9 Production Launch Preflight Validator.

Verifies environment secrets, staff credentials, database TLS, and live
payment/SMS provider flags before cutover.

Usage:
  python scripts/preflight_check.py
"""

import os
import sys
from collections.abc import Mapping

_REQUIRED_SECRETS = (
    "JWT_SECRET",
    "LEDGER_HMAC_KEY",
    "TOKEN_HMAC_KEY_CURRENT",
    "PARTNER_HMAC_KEY",
    "CHUI_WEBHOOK_SECRET",
    "PAYSTACK_SECRET_KEY",
    "AT_API_KEY",
)

_CI_PUBLIC_HASHES = {
    "$2b$12$8HFMUTxWJ/f.HdEB5WY9C.YaGuNWjxAefDWhR.UAmeklNDCoxpWhO",
    "$2b$12$SC7SZ7Le48uTOwfAYWpPxu/YSIhgjodpa5eIxEFz7Q0.vGovVWFZa",
    "$2b$12$WUnfFZS4BgXKEYyacQ.aZ.q82qZUxOu9O9UAYpv7aCY4a/2ZZv.iC",
}


def run_preflight_checks(env: Mapping[str, str] | None = None) -> list[str]:
    """Return a list of blocking production readiness errors (empty list = ready)."""
    cfg = dict(os.environ) if env is None else dict(env)
    errors: list[str] = []

    environment = cfg.get("ENVIRONMENT", "development").strip().lower()
    if environment != "production":
        errors.append(
            f"ENVIRONMENT must be 'production' for launch preflight (got {environment!r})"
        )

    for key in _REQUIRED_SECRETS:
        val = cfg.get(key, "").strip()
        if len(val) < 32:
            errors.append(f"{key} must be at least 32 characters")
        elif "ci-dummy" in val or "changeme" in val.lower():
            errors.append(f"{key} contains a placeholder/CI value")

    db_url = cfg.get("DATABASE_URL_MAIN", "").strip()
    if not db_url.startswith(("postgres://", "postgresql://")):
        errors.append(
            "DATABASE_URL_MAIN must be a valid postgres:// or postgresql:// URI"
        )
    elif "sslmode=require" not in db_url and "sslmode=verify-full" not in db_url:
        errors.append(
            "DATABASE_URL_MAIN must enforce TLS (sslmode=require or sslmode=verify-full)"
        )

    paystack_key = cfg.get("PAYSTACK_SECRET_KEY", "").strip()
    if paystack_key and not paystack_key.startswith("sk_live_"):
        errors.append(
            "PAYSTACK_SECRET_KEY must be a live key (sk_live_...) in production"
        )

    at_env = cfg.get("AT_ENVIRONMENT", "").strip().lower()
    if at_env != "production":
        errors.append(f"AT_ENVIRONMENT must be 'production' (got {at_env!r})")

    console_origins = [
        o.strip() for o in cfg.get("CONSOLE_ORIGIN", "").split(",") if o.strip()
    ]
    if any(not o.startswith("https://") for o in console_origins):
        errors.append("CONSOLE_ORIGIN must use https://")

    # Shared staff logins are refused in production, so these are not needed.
    # A public CI hash here still means a test environment was copied over.
    for role_prefix in ("STAFF_ENROL", "STAFF_FULF", "STAFF_AUDIT"):
        if cfg.get(f"{role_prefix}_PIN_HASH", "").strip() in _CI_PUBLIC_HASHES:
            errors.append(
                f"{role_prefix}_PIN_HASH is still using the public CI test PIN hash"
            )

    return errors


if __name__ == "__main__":
    issues = run_preflight_checks()
    if issues:
        print("PREFLIGHT FAILED:")
        for issue in issues:
            print(f"  - {issue}")
        sys.exit(1)
    if not os.environ.get("TRUSTED_PROXIES", "").strip():
        print(
            "NOTE: TRUSTED_PROXIES is empty. Behind a proxy or hosting platform, all "
            "visitors then share one set of IP limits. See docs/deploy.md."
        )
    print("PREFLIGHT PASSED: all production secrets, TLS, and provider checks green.")
