# Source this before running pytest locally:
#   . .\run-tests.ps1
$env:PYTHONPATH = "src"
$env:ENVIRONMENT = "development"
$env:DATABASE_URL_MAIN = "postgresql://mtc_ci:mtc_ci_password@localhost:5432/mtc_ci"
$env:MESSAGING_ENCRYPTION_KEY = "ci-dummy-messaging-key-not-for-prod-0000"
$env:JWT_SECRET = "ci-dummy-jwt-secret-not-for-production-0000"
$env:LEDGER_HMAC_KEY = "ci-dummy-ledger-hmac-key-not-for-prod-0000"
$env:TOKEN_HMAC_KEY_CURRENT = "ci-dummy-token-hmac-key-not-for-prod-0000"
$env:PARTNER_HMAC_KEY = "ci-dummy-partner-hmac-key-not-for-prod-000"
$env:STAFF_ENROL_ID = "ENROL-04"
$env:STAFF_ENROL_PIN_HASH = '$2b$12$8HFMUTxWJ/f.HdEB5WY9C.YaGuNWjxAefDWhR.UAmeklNDCoxpWhO'
$env:STAFF_FULF_ID = "FULF-08"
$env:STAFF_FULF_PIN_HASH = '$2b$12$SC7SZ7Le48uTOwfAYWpPxu/YSIhgjodpa5eIxEFz7Q0.vGovVWFZa'
$env:STAFF_AUDIT_ID = "AUDIT-02"
$env:STAFF_AUDIT_PIN_HASH = '$2b$12$WUnfFZS4BgXKEYyacQ.aZ.q82qZUxOu9O9UAYpv7aCY4a/2ZZv.iC'
$env:DB_COMMAND_TIMEOUT = "30"
