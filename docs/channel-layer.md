# Channel Layer - Architecture Note

Status: shipped on `main`. This doc describes what the channel layer does,
what it does not do, and how to extend it. Intended for a technical buyer
or maintainer inheriting this codebase.

## Purpose

The platform reaches requesters and donors on three channels (SMS, WhatsApp,
USSD), plus room to add Telegram, email, or push later. Before this layer,
each channel was its own route + send path + retry logic. WhatsApp could not
be used for any system-generated message - only SMS could, because the
notification service called the SMS service inline.

After this layer, notify() is channel-agnostic. Callers declare which
channels they want; each notification routes through the appropriate
adapter, using the existing transactional outbox for reliability.

## What is shipped (on main, tested)

- `channel/base.py` - ChannelMessage, ChannelAdapter protocol, ChannelRegistry
- `channel/session.py` - SessionStore interface + MemorySessionStore
- `channel/sms.py` - SmsAdapter (wraps Africa's Talking send_sms)
- `channel/whatsapp.py` - WhatsAppAdapter (Twilio Cloud API)
- `channel/registry_default.py` - production registry with both channels
- `outbox/dispatcher.py` - routes an outbox row to the right adapter by topic
- `workers/outbox_worker.py` - handles sms_delivery and whatsapp_send
- `notifications/service.py` - notify(channels=[...]) writes one outbox
  row per requested channel
- `routes/whatsapp_webhook.py` - Twilio inbound, signed, deduplicated
- `routes/sms.py`, `routes/ussd.py` - AT inbound (pre-existing, unchanged)

## Reliability guarantees

- Every outbound message flows through the transactional outbox
- Exponential backoff retries: 30s, 60s, 120s, 240s, capped at 1h
- Dead-lettering after max_attempts with last_error recorded
- Idempotent delivery via notification_id check
- Inbound signature verification on Twilio and Paystack webhooks
- MessageSid deduplication for Twilio retries

## What the layer does NOT do

Honest scope:

1. USSD session state still uses the sms_sessions table. The new SessionStore
   interface exists but no PostgresSessionStore is wired. Current /ussd route
   parses accumulated text parameter and works correctly for AT's design.
2. No Redis-backed session store (needed only at multi-worker scale).
3. No "send via BOTH and require both" - either/or only.
4. No template management UI - Twilio Content SID config via env vars.
5. WhatsApp inbound is stateless - handles MENU, HELP, STATUS, COLLECT <PIN>.

## How to extend with a new channel

1. Create `channel/<new>.py` implementing ChannelAdapter
2. Add branch to notify() that enqueues outbox row with new topic
3. Add entry to TOPIC_TO_KIND in outbox/dispatcher.py
4. Add handler in workers/outbox_worker.py::DEFAULT_HANDLERS
5. Register in channel/registry_default.py
6. Add test file mirroring test_channel_sms.py

Time to add a new channel: ~2 hours for a competent maintainer.

## Deployment notes

- Inbound webhooks handled by the API process (FastAPI routes)
- Outbound requires the worker: python backend/scripts/run_worker.py
- Serverless (Vercel) cannot run the worker - host migration to a
  container runtime (Railway, Fly, Render) is required for production
- alembic upgrade head on deploy; channel layer added no migrations
