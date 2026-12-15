# Mutual Circle Frontend

Single-page web app for the Mutual Circle platform, built with **React 19, TypeScript, Vite and Tailwind CSS 4**. One codebase serves the public landing page, the requester app, the donor portal and the SMS/USSD/WhatsApp channel simulators. Staff use a separate app, in [`../console`](../console/README.md).

> Part of the [Mutual Circle monorepo](../README.md). Backend docs: [../backend/README.md](../backend/README.md).

---

## Contents

1. [Tech stack](#tech-stack)
2. [Quickstart](#quickstart)
3. [Scripts](#scripts)
4. [Configuration](#configuration)
5. [Routes and apps](#routes-and-apps)
6. [Architecture](#architecture)
7. [API client behaviour](#api-client-behaviour)
8. [Payments flow](#payments-flow)
9. [Identity and privacy](#identity-and-privacy)
10. [Design system](#design-system)
11. [Internationalisation](#internationalisation)
12. [Accessibility](#accessibility)
13. [Deployment](#deployment)
14. [Quality gates](#quality-gates)
15. [Project structure](#project-structure)
16. [Troubleshooting](#troubleshooting)

---

## Tech stack

| Area | Choice |
| :--- | :--- |
| UI | React 19, function components and hooks |
| Language | TypeScript (strict-friendly, `noEmit` type check) |
| Build | Vite 8 with `@vitejs/plugin-react` |
| Styling | Tailwind CSS 4 (`@tailwindcss/vite`) plus CSS design tokens |
| Motion | `motion` (respects `prefers-reduced-motion`) |
| Icons | `lucide-react` |
| Fonts | Cormorant Garamond (display) and Inter (UI), self-hosted via `@fontsource` |
| Routing | Lightweight path-based router in `App.tsx` with lazy-loaded apps |
| State | React Context (`AppContext`) and local component state |

## Quickstart

**Prerequisites:** Node.js 20+ and a running backend (see [backend quickstart](../backend/README.md#quickstart)).

```bash
cd frontend
npm install --legacy-peer-deps
npm run dev
```

Open <http://localhost:3000/mutual-circle/>.

The dev server listens on `0.0.0.0:3000`, so you can test on a phone over your LAN. The app talks to `http://127.0.0.1:8000` by default; to point elsewhere, create `frontend/.env`:

```dotenv
VITE_API_URL=http://192.168.1.20:8000
```

> `--legacy-peer-deps` matches what CI uses.

## Scripts

| Command | What it does |
| :--- | :--- |
| `npm run dev` | Vite dev server on port 3000 with HMR |
| `npm run build` | Production build to `dist/` with vendor chunking (`vendor-react`, `vendor-lucide`) |
| `npm run preview` | Serve the built `dist/` locally |
| `npm run lint` | Type check with `tsc --noEmit` (this is the CI lint gate) |
| `npm run clean` | Remove `dist/` |
| `npm run deploy` | Build, copy `index.html` to `404.html` (SPA fallback), publish `dist/` to GitHub Pages via `gh-pages` |

From the repo root, `npm run build` installs and builds the frontend (used by Vercel).

## Configuration

Vite reads variables **at build time**, so changing them requires a rebuild.

| Variable | Default | Description |
| :--- | :--- | :--- |
| `VITE_API_URL` | `http://127.0.0.1:8000` | Backend base URL. Use `/api` when the API is served from the same Vercel project. |
| `VITE_CONSOLE_URL` | `http://localhost:5180` in dev, none in a build | The staff console's address. `/admin` points staff there. |
| `VITE_DEMO_MODE` | `true` | Demo mode makes up the requester's sign-in code and shows it on screen. Set to `false` to text real codes. **Production needs `false`**: its backend signs nobody in without a checked code. |

> **There is no mock-data mode.** An empty `VITE_API_URL` falls back to localhost, not to mocks. A deployed build without the variable set will try to reach `127.0.0.1:8000` and fail.

Copy `.env.example` as a starting point. Never put secrets in `VITE_*` variables: they are embedded in the public bundle.

## Routes and apps

Routing matches on the **last URL path segment**, so the app works under any base path. The base is `/mutual-circle/` by default and `/` when the `VERCEL` env var is present (see `vite.config.ts`).

| Path | App | Audience |
| :--- | :--- | :--- |
| `/` | Landing (`pages/Landing`) | Public marketing page |
| `/app`, `/requester` | `RequesterApp` | Beneficiaries: swap and pool requests, status, bench, settings |
| `/donor` | `DonorApp` | Donors: give, pledge, impact, leaders |
| `/donor/payment-return` | `PaymentReturn` | Paystack redirect target; verifies the transaction |
| `/admin` | `StaffMovedApp` | Tells staff that the console has moved, with a link to it |
| `/sms` | `SmsSimulatorApp` | SMS channel simulator |
| `/ussd` | `UssdSimulatorApp` | USSD channel simulator |
| `/whatsapp` | `WhatsAppSimulatorApp` | WhatsApp channel simulator |
| `/bench` | `BenchApp` | Peer-support area (currently reads from the main database) |
| `/architecture` | `ArchitectureApp` | Interactive system architecture view |
| `/pitch` | `PitchHarness` | Demo and pitch harness |

Every app is code-split with `React.lazy`, so visitors only download the code for the surface they open.

## Architecture

```mermaid
flowchart TB
    Main[main.tsx] --> App[App.tsx<br/>route + ErrorBoundary + Suspense]
    App --> Apps[apps/*<br/>one shell per audience]
    Apps --> Comp[components/*<br/>feature UI]
    Comp --> UI[ui/ + components/ui/<br/>design primitives]
    Comp --> Ctx[context/AppContext]
    Comp --> Lib[lib/apiClient.ts]
    Lib --> API[(Backend /api/v1)]
```

- **`apps/`** are thin audience shells (navigation, layout, session handling).
- **`components/<Area>/`** hold feature screens and flows (`PoolFlow`, `SwapFlow`, `GiveFlow`, `PledgeFlow`, …).
- **`ui/` and `components/ui/`** are reusable primitives (`Button`, `Card`, `Sheet`, `Chip`, `Accordion`, charts, navigation).
- **`lib/`** holds framework-free helpers (API client, hashing, CSV export, compliance and demo flags).
- **`i18n/`** keeps all landing-page copy out of JSX.
- A top-level **`ErrorBoundary`** prevents a single failure from blanking the app.

## API client behaviour

`src/lib/apiClient.ts` is the single gateway to the backend. Notable behaviour:

- **Idempotency keys.** Mutating calls send a generated `Idempotency-Key` (UUID), so retries cannot double-submit a donation or request.
- **Backend-down circuit breaker.** After a 5xx or network failure the client marks the backend down, skips calls for **30 seconds** and shows a `BackendBanner`, then retries automatically.
- **Session expiry.** A `401` signs out whoever it was about: the donor on donor calls, otherwise the requester.
- **Subscribable state.** `subscribeBackendState(listener)` lets UI react to connectivity changes.
- **Typed responses.** Shared types live in `src/types/index.ts`.

## Payments flow

Donations and pledges use **Paystack hosted checkout** (M-Pesa or card, in KES):

1. The donor creates a donation or pledge.
2. `usePaystackCheckout` calls the backend pay endpoint, which returns an `authorization_url`.
3. The hook only follows the URL if it starts with `https://`, then redirects the browser.
4. Paystack returns the donor to `/donor/payment-return?reference=...`.
5. `PaymentReturn` verifies the reference with the backend (`GET /payments/verify/{reference}`) and shows the outcome.

Set the backend's `PAYSTACK_CALLBACK_URL` to the deployed `.../donor/payment-return` URL.

## Identity and privacy

- **Requesters** sign in with a phone number and a 6-digit SMS code; the backend returns a keyed-HMAC token. In demo mode no SMS is sent and the code proves nothing (see [`docs/auth.md`](../docs/auth.md#known-limitations)).
- **Donors** sign in with a 6-digit SMS code too, in every mode. The session token is kept in `localStorage` (`mtc-donor-session`) for 30 days and sent as `X-Donor-Session`. Signing in with the same number on any device brings back the same history. The server keeps only a one-way hash of the number.
- **Staff** do not sign in here.
- The UI never shows which cash donation funded which request, because no such link exists. A donor's *pledge*, once matched by fulfilment, does show the linked request reference (never the recipient).

## Design system

Tokens live in `src/theme/tokens.css`, with Tailwind 4 layered on top.

| Token | Value |
| :--- | :--- |
| Canvas | `#FAF8F4` |
| Surface | `#FFFFFF` |
| Ink | `#111111` |
| Muted | `#4A4F4B` |
| Accent | `#1F6B4A` |
| Sage | `#DCE8E0` |
| Dark band | `#0F1E17` |

- **Type:** Cormorant Garamond (500) for display at 32px and up; Inter for everything else; 14px minimum body size.
- **Components:** the editorial primitives (`ScreenHeader`, `EditorialRow`, `StatDisplay`, `IconTile`, `SegmentedControl`) in `src/ui/` are the preferred building blocks for new screens.
- **Buttons:** default, hover, `focus-visible` (2px green outline), pressed (scale 0.98), disabled (50% opacity).

## Internationalisation

All landing-page copy lives in `src/i18n/en.ts` and is read through `LanguageContext`. Add new strings there rather than hardcoding them in JSX. Adding a language means adding a sibling file and registering it in `src/i18n/index.ts`.

## Accessibility

- Keyboard-operable tab interfaces (`role="tablist"`, arrow/Home/End navigation, roving tabindex).
- Async states use `aria-busy`, `role="alert"` and `aria-live` regions.
- Visible `focus-visible` outlines throughout.
- Every animation honours `prefers-reduced-motion`.

## Deployment

### Vercel (recommended with the bundled API)

`vercel.json` at the repo root builds the frontend, serves `frontend/dist`, routes `/api/*` to the FastAPI serverless function in `api/index.py` and rewrites everything else to `index.html`.

Set in **Project Settings → Environment Variables**:

```dotenv
VITE_API_URL=/api
VITE_CONSOLE_URL=https://console.example.org
VITE_DEMO_MODE=false
```

### GitHub Pages

```bash
VITE_API_URL=https://your-api.example.com \
VITE_CONSOLE_URL=https://console.example.org \
VITE_DEMO_MODE=false npm run deploy
```

`predeploy` copies `index.html` to `404.html` so deep links such as `/mutual-circle/donor` work. The site is served from the `/mutual-circle/` base path. The backend already allows the `https://lowellowuor.github.io` origin in CORS.

### Any static host

```bash
npm run build      # outputs dist/
```

Serve `dist/` with an SPA fallback to `index.html`. Remember the `base` setting in `vite.config.ts` (`/mutual-circle/` unless `VERCEL` is set), and add your origin to the backend CORS list.

## Quality gates

CI runs on Node 20:

```bash
npm install --legacy-peer-deps
npm run lint     # tsc --noEmit
npm run build
```

Run both locally before opening a pull request.

## Project structure

```text
frontend/
├── index.html
├── vite.config.ts · tsconfig.json · package.json · .env.example
└── src/
    ├── main.tsx · App.tsx · index.css
    ├── apps/              Audience shells (Requester, Donor, StaffMoved, simulators, Architecture, Bench, Pitch)
    ├── pages/             Landing, PaymentReturn
    ├── components/
    │   ├── Landing/       Marketing sections (Hero, HowItWorks, Private, ThePool, Partners, Faq, ...)
    │   ├── Requester/     Swap, pool, status timeline, bench, household, intake survey, simulators
    │   ├── Donor/         Give, pledge, impact, leaders, Paystack checkout hook
    │   ├── Bench/ · Architecture/ · Shared/ · layout/ · ui/
    │   └── ErrorBoundary.tsx
    ├── ui/                Editorial design primitives
    ├── context/           AppContext
    ├── lib/               apiClient, donorHash, csv, demo, hash, compliance
    ├── services/          auth, lockerPartner
    ├── i18n/              en.ts, LanguageContext, index
    ├── theme/             tokens.css
    └── types/             Shared TypeScript types
```

## Troubleshooting

| Symptom | Likely cause and fix |
| :--- | :--- |
| "Backend unreachable" banner in a deployed build | `VITE_API_URL` was not set at build time; set it and rebuild. |
| CORS error in the browser console | Your origin is not in the backend's allowed list. Add it in `backend/src/mtc/main.py`. |
| Blank page or 404 on deep links | Host lacks an SPA fallback. Use `npm run deploy` (adds `404.html`) or configure rewrites to `index.html`. |
| Assets 404 on a custom domain | `base` is `/mutual-circle/`; set `VERCEL=1` at build time or edit `vite.config.ts` for a root deployment. |
| Paystack return page can't verify | Backend `PAYSTACK_CALLBACK_URL` doesn't match the deployed return route. |
| `npm install` peer-dependency errors | Use `npm install --legacy-peer-deps`. |
| Donor history disappeared | The session ended or the browser's storage was cleared. Sign in again with the same phone number. |
| Requesters get "Verification failed (403)" | The site was built in demo mode against a backend that checks codes. Rebuild with `VITE_DEMO_MODE=false`. |

---

Copyright (c) 2026 Mutual Circle. All rights reserved. See [`../LICENSE`](../LICENSE).
