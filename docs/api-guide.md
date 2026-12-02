# Mutual Circle API - Frontend Developer Guide (v1.0.0)

## Base URL & Interactive Docs
- Versioned Base Path: /api/v1 (unprefixed paths remain active as legacy aliases).
- Interactive Swagger UI: GET /docs
- ReDoc Reference: GET /redoc
- Machine-Readable Schema: GET /openapi.json (or generate via python backend/scripts/export_openapi.py)

## Generate a Typed TypeScript Client
Run: npx openapi-typescript http://127.0.0.1:8000/openapi.json -o src/types/api.d.ts

## Authentication Modes
- Requester (Web / USSD / Mobile): X-Token header
- Staff Console (enrolment, fulfilment, audit): Authorization Bearer JWT from POST /api/v1/staff/login
- Partner (Retailer / Hospital / Locker): X-Partner-Id, X-Partner-Key-Id, X-Timestamp, X-Nonce, X-Partner-Signature

## Standard JSON Error Envelope
Every 4xx / 5xx error returns {"ok": false, "reason": "...", "status": <int>}.
