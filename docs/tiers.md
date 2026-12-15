# Verification Tiers

Source of truth: `backend/src/mtc/requests_/tiers.py`. Tiers decide how much checking a request gets before money or goods move.

## Rules

`assign_tier(category, amount_pence)`:

| Condition | Tier |
| :--- | :--- |
| `category == "swap_bundle"` | 1 |
| `amount_pence >= 500_000` (KES 5,000) | 3 |
| otherwise (utility, school fee, hospital invoice under KES 5,000) | 2 |

`initial_status(tier)`:

| Tier | Initial status | Meaning |
| :--- | :--- | :--- |
| 1 | `verified` | Self-declared, rate-limited, sampled audit. Ready for pickup immediately. |
| 2 | `pending_evidence` | The requester must upload a photo of the bill. Staff review it before the request becomes `verified`. |
| 3 | `pending_check` | Awaits the OCR check in the audit queue. |
| 4 | *(none)* | Anomaly handling. Never assigned automatically: no amount or category maps to tier 4. |

Constant: `TIER_3_THRESHOLD_PENCE = 500_000`.

## Flows

**Swap (food bundle), Tier 1.** Created as `verified` with a 6-digit locker PIN, held for 7 days. The requester collects with the PIN, or the locker reports it through a webhook, and the request becomes `collected`. See [api.md](./api.md).

**Pool request, Tier 2 (under KES 5,000).**

1. `POST /requests/pool` creates the request as `pending_evidence`.
2. The requester uploads a photo: `POST /requests/pool/{id}/evidence` (JPEG, PNG or PDF, 5 MB max) moves it to `pending_check`.
3. Audit staff review it in the Evidence queue: **approve** sets `verified` (the requester is notified), **reject** sets `rejected` with a reason.
4. Fulfilment can now dispatch or issue a voucher ([payout.md](./payout.md)).

**Pool request, Tier 3 (KES 5,000 or more).**

1. `POST /requests/pool` creates the request as `pending_check`.
2. The requester can add one photo of the bill with `POST /requests/pool/{id}/evidence`. The status does not change.
3. Audit staff process it in the OCR queue; `POST /audit/ocr/{id}/complete` sets `verified`.
4. Dispatch is refused with `409` until the request is `verified`.

**Tier 4.** Audit staff can route a flagged request with `POST /audit/flags/{id}/route-tier4`. They can also clear a false positive with `POST /audit/flags/{id}/clear` (a note is required).

## Related controls

- **Daily limits** per requester token: 25 requests and KES 100,000.
- **One settlement per object:** the ledger rejects a second settlement for the same `object_hash`, so the same bill cannot be paid twice (`409` on dispatch).
- **Withdrawal** is allowed from `verified`, `pending_check` and `pending_evidence`.

## Where used

- `create_swap` in `mtc/requests_/swap.py`
- `create_pool` in `mtc/requests_/pool.py`

## Test coverage

`tests/test_requests.py` and `tests/test_dispatch.py` cover tier assignment, the dispatch guard while a Tier 3 request is `pending_check`, OCR completion setting `verified`, and dispatch succeeding afterwards.
