"""Application configuration.

Loads from .env at the backend root. Secrets default to empty strings for
local development convenience. Production startup fails if any required
secret is missing or shorter than 32 characters -- see
`mtc.main._validate_secrets` for the exact set of validated keys.
"""

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    environment: str = "development"
    log_level: str = "info"

    database_url_main: str = ""
    database_url_bench: str = ""
    database_url_messaging: str = ""

    ledger_hmac_key: str = ""
    token_hmac_key_current: str = ""
    token_hmac_key_previous: str = ""
    messaging_encryption_key: str = ""
    jwt_secret: str = ""
    partner_hmac_key: str = ""
    chui_webhook_secret: str = ""

    # Paystack (donations + pledges). The secret key lives only in
    # backend/.env, which is gitignored. Test keys start with sk_test_.
    paystack_secret_key: str = ""
    paystack_webhook_secret: str = ""
    min_pool_reserve_pence: int = 0
    # ISO currency sent to Paystack. Amounts are always sent in the
    # currency's lowest unit, which is what *_pence columns already hold.
    paystack_currency: str = "KES"
    # Frontend page Paystack redirects the donor to after checkout.
    # Paystack appends ?trxref=...&reference=... to this URL.
    paystack_callback_url: str = (
        "http://localhost:3000/mutual-circle/donor/payment-return"
    )

    at_environment: str = "sandbox"
    at_username: str = "sandbox"
    at_api_key: str = ""
    at_sender_id: str = ""
    at_webhook_secret: str = ""
    at_allowed_ips: str = ""
    otp_required: bool = False
    metrics_token: str = ""
    # Optional error reports (see mtc.observability.sentry). Empty = off.
    sentry_dsn: str = ""
    # Tier 2 photo evidence (R.U.T.H §4.3 fallback path)
    evidence_storage_dir: str = "uploads/evidence"
    evidence_max_size_mb: int = 5
    evidence_retention_days: int = 30

    staff_enrol_id: str = ""
    staff_enrol_pin_hash: str = ""
    staff_fulf_id: str = ""
    staff_fulf_pin_hash: str = ""
    staff_audit_id: str = ""
    staff_audit_pin_hash: str = ""

    # --- Twilio WhatsApp ---
    twilio_account_sid: str = ""
    twilio_auth_token: str = ""
    twilio_whatsapp_from: str = ""
    twilio_webhook_url: str = ""
    twilio_template_otp: str = ""
    twilio_template_request_submitted: str = ""
    twilio_template_request_fulfilled: str = ""
    twilio_template_donation_receipt: str = ""


    # --- Evidence storage ---
    evidence_storage_backend: str = "local"
    evidence_s3_endpoint_url: str = ""
    evidence_s3_bucket: str = ""
    evidence_s3_access_key: str = ""
    evidence_s3_secret_key: str = ""
    evidence_s3_region: str = "auto"
    evidence_signed_url_ttl: int = 300

settings = Settings()
