# Ledger and Anchoring

How the ledger is built, how its history is made tamper-evident, and how to verify a published anchor.

## The ledger

Two tables work together (migrations 001, 025, 026):

| Table | Role |
| :--- | :--- |
| `ledger_entries` | Append-only event log. Each row has `object_hash`, `category`, `amount_pence`, `settled_by_hash`, `previous_entry_hash`, `entry_hash`. |
| `ledger_postings` | Double-entry lines for an entry: `(entry_id, account_code, amount_pence)`. |

### Hash chain

Each entry's hash is

```text
entry_hash = HMAC-SHA256(LEDGER_HMAC_KEY,
                         previous_entry_hash | object_hash | category | amount_pence | settled_by_hash)
```

The first entry's `previous_entry_hash` is `GENESIS`. Appends take the latest row with `SELECT ... FOR UPDATE`, so concurrent writers are serialised and the chain cannot fork. `object_hash` is unique, so the same object can be settled only once (`DuplicateObjectError`, returned as `409`).

`GET /ledger/public` recomputes the whole chain on every call and reports `chain_ok` and, if broken, where (`chain break` or `tamper detected`).

### Double-entry postings

`post_transaction()` writes one entry plus its postings atomically. Postings must sum to zero, enforced twice: in code before insert, and by a **deferred constraint trigger** (`ledger_postings_balance`) that checks the sum at COMMIT.

| Account | Kind | Meaning |
| :--- | :--- | :--- |
| `CASH` | asset | Cash held |
| `DONATIONS_IN` | revenue | Cumulative donations received (credit-normal) |
| `FULFILMENTS_OUT` | expense | Cumulative fulfilments paid |

| Event | Postings |
| :--- | :--- |
| Donation or pledge paid | `CASH` +N, `DONATIONS_IN` -N |
| Dispatch | `FULFILMENTS_OUT` +N, `CASH` -N |

Identity checked by `GET /audit/reconcile`: all balances sum to 0, so `CASH == -DONATIONS_IN - FULFILMENTS_OUT`. It also reports pledge amounts reserved (`awaiting_match`) and matched. Only money-in and direct dispatch post today; see [payout.md](./payout.md#what-reaches-the-ledger).

Allowed `category` values include `donation` and `pledge` (migrations 027, 028) alongside request categories.

## Anchors

An **anchor** is a signed manifest of the ledger at a moment in time. It lets an auditor confirm that the operator published exactly this snapshot no later than the signed time, and exposes later changes to the exported data.

Manifest fields: `version` (1), `scheme` (`hmac-v1`), `anchored_at` (UTC), `entry_count`, `head_hash`, `snapshot_sha256` (SHA-256 of the exact public CSV). The signature is `HMAC-SHA256` over the canonical JSON (sorted keys, no whitespace) of the manifest, and `key_id` is `SHA-256` of the secret so an auditor can tell which key signed it without learning the key.

### Trust model (read this before relying on anchors)

- Signing uses a **shared secret**, `LEDGER_ANCHOR_HMAC_KEY`. The operator and any **named auditor given the key under written agreement** can verify an anchor. **Third parties without the key cannot.** This is not public, independent verification.
- The per-entry chain uses a different secret (`LEDGER_HMAC_KEY`), which the operator holds. An outside party cannot recompute those hashes, so do not describe anchors as independent validation of the internal chain.
- The two keys are separate: compromise of one does not reveal the other.
- To move to public verification later, add an `ed25519-v1` scheme and a new signing path. Existing `hmac-v1` anchors stay valid.

## Publish anchors

Publishing is a deployment task. The script is `backend/scripts/publish_ledger_anchor.py`; `.github/workflows/anchor.yml` runs it hourly (cron `17 * * * *`, also manual dispatch).

**1. Generate the signing key** (32 random bytes, base64) and store it in the secret manager. Never commit it.

```bash
python -c "import base64, os; print(base64.b64encode(os.urandom(32)).decode())"
```

**2. Apply migration `029_ledger_anchors`** (`alembic upgrade head`).

**3. Create a public git repository for anchors** and give the publisher push access.

**4. Configure the publisher.** Required environment:

| Variable | Meaning |
| :--- | :--- |
| `DATABASE_URL_MAIN` | Database to read the ledger from and record anchors in |
| `LEDGER_ANCHOR_HMAC_KEY` | Base64 key that decodes to at least 32 bytes |
| `LEDGER_ANCHOR_REPO_DIR` | Clean local checkout of the anchors repository |
| `LEDGER_ANCHOR_REPO_URL` | Expected `origin` URL. The script refuses to push if `origin` differs. |

For the GitHub workflow, set the repository variable `LEDGER_ANCHOR_REPO` (`owner/name`) and the secrets `LEDGER_ANCHOR_REPO_TOKEN`, `ANCHOR_DATABASE_URL_MAIN` and `LEDGER_ANCHOR_HMAC_KEY`.

**What the script does:** refuses a dirty checkout or a mismatched origin; reads the full ledger and renders the canonical CSV; builds and signs the manifest; inserts it into `ledger_anchors` (idempotent on `snapshot_sha256` and `entry_count`); writes `anchors/<entry_count>-<snapshot_sha256>.json` (refusing to overwrite a different file); copies `verify_ledger_anchor.py` into the repo; commits and pushes.

Anchors are also listed by `GET /ledger/anchors`, and `GET /ledger/head` shows the live head plus the latest anchor.

## Verify an anchor

You need the anchor JSON, the matching CSV, and the shared key.

**1. Fetch the CSV as of the anchor** (not the current ledger), using the anchor `id` from `GET /ledger/anchors`:

```bash
curl -o ledger.csv "https://<backend>/api/v1/ledger/public.csv?anchor_id=<N>"
```

The response carries `X-Anchor-Match: true` when the rows hash to the anchor's `snapshot_sha256`. If the underlying ledger changed since the anchor, the endpoint returns HTTP `500` (`anchor_mismatch`) instead of silently wrong data.

**2. Run the verifier:**

```bash
python verify_ledger_anchor.py anchor.json ledger.csv [HMAC_KEY_B64]
# or: LEDGER_ANCHOR_HMAC_KEY=... python verify_ledger_anchor.py anchor.json ledger.csv
```

It checks, in order: the key decodes to at least 32 bytes; the key matches the anchor's `key_id`; the scheme is `hmac-v1`; the signature; the CSV digest; the row count; the `previous_entry_hash` links from `GENESIS`; and that the final `entry_hash` equals the anchor's `head_hash`. Any failure exits with a `FAIL:` message; success prints `OK: signature valid; N entries; head <hash>`.

## Public export

`GET /ledger/public.csv` columns: `id, object_hash, category, amount_pence, previous_entry_hash, entry_hash, created_at` (UTC ISO-8601). It does not include `settled_by_hash`, so staff identity is never exported.
