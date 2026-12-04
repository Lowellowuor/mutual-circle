import hashlib
import hmac
import json
import os
import random

from locust import HttpUser, between, task


class MutualCircleFullOpsUser(HttpUser):
    wait_time = between(0.3, 1.2)

    def on_start(self):
        self.secret = os.getenv(
            "PAYSTACK_WEBHOOK_SECRET", "whsec_local_smoke_test_secret_32_chars!"
        )
        self.req_id = os.getenv("LOAD_TEST_REQUEST_UUID", "")
        self.inst_id = os.getenv("LOAD_TEST_INSTITUTION_UUID", "")
        self.pay_ref = os.getenv("LOAD_TEST_PAY_REF", "")
        self.auth_headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {os.getenv('LOAD_TEST_BEARER_TOKEN', '')}",
        }
        self.donor_headers = {
            "X-Donor-Hash": os.getenv("LOAD_TEST_DONOR_HASH", ""),
        }
        self.token_headers = {
            "X-Token": os.getenv("LOAD_TEST_X_TOKEN", ""),
        }

    def _confirm_body(self, prefix: str):
        body = {
            "bank_transaction_ref": f"{prefix}_{random.randint(100000, 999999)}",
            "kplc_token": f"TOK{random.randint(100000000000, 999999999999)}",
        }
        if self.inst_id:
            body["institution_id"] = self.inst_id
        return body

    def _post_confirm(self, prefix: str, task_name: str):
        if not self.req_id:
            return
        with self.client.post(
            f"/api/v1/admin/institutional-payments/{self.req_id}/confirm",
            json=self._confirm_body(prefix),
            headers=self.auth_headers,
            name=task_name,
            catch_response=True,
        ) as res:
            if res.status_code in (200, 409):
                res.success()
            else:
                res.failure(f"HTTP {res.status_code}: {res.text[:200]}")

    @task(3)
    def school_fees_confirm_flow(self):
        self.client.get(
            "/api/v1/admin/institutional-payments/queue",
            headers=self.auth_headers,
            name="GET /api/v1/admin/institutional-payments/queue",
        )
        self._post_confirm("SCH_REF", "POST confirm (school_fees)")

    @task(3)
    def hospital_bill_confirm_flow(self):
        self._post_confirm("HOS_REF", "POST confirm (hospital_bill)")

    @task(3)
    def kplc_confirm_flow(self):
        self._post_confirm("KPLC_REF", "POST confirm (kplc)")

    @task(2)
    def payment_verify_and_messages(self):
        if self.pay_ref and self.donor_headers.get("X-Donor-Hash"):
            self.client.get(
                f"/api/v1/payments/verify/{self.pay_ref}",
                headers=self.donor_headers,
                name="GET /api/v1/payments/verify/{ref}",
            )
        if (
            self.token_headers.get("X-Token")
            and len(self.token_headers["X-Token"]) >= 24
        ):
            with self.client.get(
                "/api/v1/notifications/mine",
                headers=self.token_headers,
                name="GET /api/v1/notifications/mine",
                catch_response=True,
            ) as res:
                if res.status_code == 200:
                    res.success()
                else:
                    res.failure(f"HTTP {res.status_code}: {res.text[:200]}")

    @task(2)
    def paystack_webhook_confirmation(self):
        raw_body = json.dumps(
            {
                "event": "transfer.success",
                "data": {
                    "reference": f"TRF_{random.randint(100000, 999999)}",
                    "amount": 500000,
                    "currency": "KES",
                },
            }
        ).encode("utf-8")
        sig = hmac.new(
            self.secret.encode("utf-8"), raw_body, hashlib.sha512
        ).hexdigest()
        hdrs = {
            "Content-Type": "application/json",
            "X-Paystack-Signature": sig,
        }
        self.client.post(
            "/api/v1/paystack/webhook",
            data=raw_body,
            headers=hdrs,
            name="POST /api/v1/paystack/webhook",
        )
