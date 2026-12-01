# Verifying an anchored ledger snapshot

The API exposes the current ledger head at `/ledger/head` and signed snapshots at `/ledger/anchors`. The publisher records an Ed25519 signature over a manifest containing the UTC publication time, entry count, ledger head, and SHA-256 digest of the exact public CSV export. It publishes immutable manifest files and the verifier script to the configured public git repository.

## Configure the signer

Generate a single 32-byte HMAC secret, put it in the deployment secret store, and distribute it to named auditors under written agreement. The operator and auditors can verify anchors; third parties cannot without the shared key. Never commit the secret. To upgrade to public verification later, add an `ed25519-v1` scheme value and a new sign path; existing `hmac-v1` anchors remain valid.

```sh
python -c "import base64, os; print('LEDGER_ANCHOR_HMAC_KEY='+base64.b64encode(os.urandom(32)).decode())"
```

Apply Alembic migration `029_ledger_anchors`, then configure `DATABASE_URL_MAIN`, `LEDGER_ANCHOR_PRIVATE_KEY`, `LEDGER_ANCHOR_REPO_DIR`, and `LEDGER_ANCHOR_REPO_URL` for the publisher. The repo directory must be a clean checkout; its `origin` must exactly match the explicitly configured public URL. Provide git push credentials through the runner?s normal credential helper. The publisher refuses a dirty checkout or a mismatched origin.

Run `python backend/scripts/publish_ledger_anchor.py` from the project root on an hourly trusted scheduler. The script persists or reuses the anchor record, then pushes the immutable signed manifest and verifier to the public repository. Schedule and secret setup are deployment tasks; no external repository is created or modified by this code change.

## Verify an anchor

Download an anchor JSON file from the public repository, then fetch the CSV as-of that anchor (not the current state) using the anchor's `id` (visible in `/ledger/anchors`):

```sh
curl -o ledger.csv 'https://<backend>/ledger/public.csv?anchor_id=<N>'
```

The endpoint returns the exact rows whose CSV bytes were hashed into the anchor's `snapshot_sha256`, with header `X-Anchor-Match: true`. If the underlying ledger has been altered since the anchor, the endpoint returns HTTP 500 (`anchor_mismatch`) rather than silently-wrong bytes.

Run the verifier included in that repository:

```sh
python verify_ledger_anchor.py anchor.json ledger.csv PINNED_PUBLIC_KEY_B64
```

The verifier checks the signature, pinned key id, CSV digest, row count, head hash, and previous-hash links. This proves the operator published that exact snapshot no later than the signed anchor time and exposes later changes to the export. The ledger entries themselves use a secret HMAC key, so a third party cannot independently recompute those per-entry HMACs. Do not describe this as independent validation of the internal HMAC chain. A public key returned by the same API or stored only beside the anchor is not an independent trust source.
