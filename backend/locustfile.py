"""Comprehensive Mutual Circle load test.

Personas weighted by realistic traffic mix. Fixture-dependent personas
only load if load-test-state.json exists and has the required data.

Run after: python scripts/seed_load_test.py
"""
import hashlib
import hmac
import json
import os
import random
import uuid
from pathlib import Path

from locust import HttpUser, between, task

WEBHOOK_SECRET = (
    os.getenv("PAYSTACK_SECRET_KEY")
    or os.getenv("PAYSTACK_WEBHOOK_SECRET")
    or "whsec_load_test_default_key_at_least_32_chars"
)


def _sign_webhook(body: bytes) -> str:
    return hmac.new(WEBHOOK_SECRET.encode(), body, hashlib.sha512).hexdigest()


_STATE_FILE = Path(__file__).parent.parent / "load-test-state.json"
STATE = {}
if _STATE_FILE.exists():
    try:
        STATE = json.loads(_STATE_FILE.read_text(encoding="utf-8"))
        print(f"[locust] loaded fixtures: {len(STATE.get('payments', []))} payments, "
              f"{len(STATE.get('request_ids', []))} requests")
    except Exception as e:
        print(f"[locust] WARNING: could not load state: {e}")
else:
    print(f"[locust] WARNING: {_STATE_FILE} not found - fixture-backed personas disabled")
    print("[locust] run: python scripts/seed_load_test.py")

FULF_TOKEN = STATE.get("staff_tokens", {}).get("fulfilment")
PARTNER_KEY = STATE.get("partner_key")
PAYMENTS = STATE.get("payments", [])


def _staff_headers():
    return {"Authorization": f"Bearer {FULF_TOKEN}"} if FULF_TOKEN else {}


def _partner_headers():
    return {"X-Partner-Key": PARTNER_KEY} if PARTNER_KEY else {}


class PublicBrowser(HttpUser):
    weight = 30
    wait_time = between(0.2, 1.5)

    @task(5)
    def campaigns(self): self.client.get("/api/v1/campaigns")

    @task(3)
    def opportunities(self): self.client.get("/api/v1/opportunities")

    @task(2)
    def helplines(self): self.client.get("/api/v1/helplines")


class WebhookReceiver(HttpUser):
    weight = 25
    wait_time = between(0.05, 0.3)

    @task
    def charge_success(self):
        ref = f"mc-don-load-{uuid.uuid4().hex[:12]}"
        payload = {"event": "charge.success", "data": {
            "id": random.randint(1, 2**31), "status": "success",
            "reference": ref, "amount": 25000, "currency": "KES", "channel": "card",
            "customer": {"email": f"load+{uuid.uuid4().hex[:8]}@example.test"},
        }}
        body = json.dumps(payload).encode()
        with self.client.post(
            "/api/v1/paystack/webhook", data=body,
            headers={"x-paystack-signature": _sign_webhook(body),
                     "Content-Type": "application/json"},
            catch_response=True,
        ) as r:
            if r.status_code >= 500: r.failure(f"5xx: {r.status_code}")
            elif r.status_code == 401: r.failure("401 - signature mismatch")
            else: r.success()


class LedgerBrowser(HttpUser):
    weight = 15
    wait_time = between(0.5, 2.0)

    @task(3)
    def head(self): self.client.get("/api/v1/ledger/head")

    @task(2)
    def public(self): self.client.get("/api/v1/ledger/public")

    @task(1)
    def csv(self): self.client.get("/api/v1/ledger/public.csv")

    @task(1)
    def anchors(self): self.client.get("/api/v1/ledger/anchors")


class HealthChecker(HttpUser):
    weight = 10
    wait_time = between(1.0, 3.0)

    @task(2)
    def health(self): self.client.get("/health")

    @task
    def root(self): self.client.get("/")


class SecurityProbe(HttpUser):
    weight = 10
    wait_time = between(1.0, 3.0)

    def _expect_rejected(self, r):
        if r.status_code in (401, 403, 404, 422): r.success()
        elif r.status_code == 200: r.failure(f"AUTH BYPASS: 200 - {r.text[:80]}")
        else: r.failure(f"unexpected {r.status_code}")

    @task(3)
    def staff_queue_no_auth(self):
        with self.client.get("/api/v1/admin/institutional-payments/queue", catch_response=True) as r:
            self._expect_rejected(r)

    @task(2)
    def staff_session_no_auth(self):
        with self.client.get("/api/v1/staff/session", catch_response=True) as r:
            self._expect_rejected(r)

    @task(2)
    def partner_me_no_auth(self):
        with self.client.get("/api/v1/partners/me", catch_response=True) as r:
            self._expect_rejected(r)


if FULF_TOKEN:
    class StaffBrowse(HttpUser):
        weight = 10
        wait_time = between(0.5, 2.0)

        @task(5)
        def queue(self):
            self.client.get("/api/v1/admin/institutional-payments/queue", headers=_staff_headers())

        @task(2)
        def session_check(self):
            self.client.get("/api/v1/staff/session", headers=_staff_headers())


if PAYMENTS:
    class VerifyPayment(HttpUser):
        weight = 5
        wait_time = between(0.5, 2.0)

        @task
        def verify(self):
            p = random.choice(PAYMENTS)
            with self.client.get(
                f"/api/v1/payments/verify/{p['reference']}",
                headers={"X-Donor-Session": p["donor_session"]},
                catch_response=True,
            ) as r:
                if r.status_code >= 500: r.failure(f"5xx: {r.status_code}")
                else: r.success()


if PARTNER_KEY:
    class PartnerTill(HttpUser):
        weight = 5
        wait_time = between(1.0, 3.0)

        @task(2)
        def me(self):
            self.client.get("/api/v1/partners/me", headers=_partner_headers())

        @task(3)
        def redemptions(self):
            self.client.get("/api/v1/partners/me/redemptions", headers=_partner_headers())