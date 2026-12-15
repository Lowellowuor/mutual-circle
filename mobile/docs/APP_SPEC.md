# Mutual Circle mobile app: product spec

Flutter app for Android and iOS. Source of truth for what the app must contain.
Working rules for this folder are in its HARD RULES file.

## What Mutual Circle is

An anonymous giving circle in Kenya (Nairobi pilot). Donors give money into a blind pool
(Paystack). People who need help ("I need help") ask for:

- **Food**: food or hygiene bundles collected from Chui smart lockers
- **Power**: KPLC prepaid electricity tokens
- **School**: school fees
- **Health**: hospital bills

Staff verify and pay on a separate WEB console. Staff and admin are NOT in this app.
Everything is recorded on a public, tamper-evident ledger. People use NICKNAMES only, never
real names. English only.

## Backend

The FastAPI backend (`../backend`) already has Paystack payment initialise/verify, the public
ledger (`GET /ledger/public`), request routes, and SMS code sign-in for donors
(`/donor-auth/otp/*`, session in `X-Donor-Session`) and for people asking for help
(`/tokens/otp/*`, session in `X-Token`). Every screen has an endpoint except donor email and
Google login, which do not exist yet.

The app therefore has a data layer:

- an abstract `Api` interface,
- `MockApi` (realistic sample data and short delays so every screen works now),
- `HttpApi` wired to the real endpoints, with TODOs for email and Google login only.

Switch with one flag: `USE_MOCK` (default `true`). `docs/BACKEND_NEEDS.md` lists every endpoint
and field the app expects (what, not how).

## Design

- Colours: `#E3F9E3`, `#A0EBA0`, `#66EC66`, `#2DE62D` (main accent), `#00DD00`.
  Ink `#0B1F0F`, muted `#44604A`, light background `#EAF8EA`.
  Dark mode: background `#06110A`, text `#EAFBEA`, muted `#A9C4AF`.
  Light, Dark and System modes, switchable in Settings and remembered.
- Glass everywhere: white 55% (dark: white 8%) + background blur ~28 + 1px border white 85%
  (dark: white 16%), radius 28-36, soft green shadow. Each screen has soft blurred green colour
  blobs behind the glass.
- Buttons: main = `#2DE62D` pill, 64 high, dark text; secondary = glass pill; final confirm =
  solid `#0B1F0F` pill. Labels with an icon are centred with the icon on the left.
- Floating glass navbar: pill shape, 68 high, floating 24 above the bottom, 20 in from the
  sides, animated active indicator. Donor tabs: Home, Give, Impact, Me. Requester tabs: Home,
  Requests, Pickups, Me.
- Poppins. Big confident titles (36-46, semibold, tight letter spacing). Very little text per
  screen, one main action per screen. Rounded outline icons, no emoji.
- Motion: page slide + fade (~350 ms, easeOutCubic) with swipe-back; buttons shrink slightly
  when pressed; main buttons go idle -> loading (pill shrinks to a circle with a spinner) ->
  success (animated tick) then move on; light haptics on taps; skeleton shimmer while loading;
  staggered fade-up lists; count-up numbers; pull to refresh; glass bottom sheets; glass
  toasts; splash logo scales in.
- Logo: two overlapping circles inside a glass circle. Used for the splash and as the Android
  adaptive app icon.

## Screens

### Everyone

- Splash (logo loads); 3-card "how the circle works" intro (first launch only); "Who are you
  today?" with two big cards: "I want to give" and "I need help".
- Notifications inbox; Public ledger for donors and the start screen only (entries: amount,
  category, time, short hash, chain verified badge; never a name or nickname; no money-in total or balance); Help & FAQ; Privacy & terms; Settings (appearance Light/Dark/System,
  notifications); No internet, error and empty states for every list; Sign out; Delete
  account (with confirm).

### Donor

- "Join the circle." with "Continue with phone" first (green pill, phone icon) -> the same
  nickname + Kenya flag/+254 screen and 6-digit SMS code screen as "I need help". Below it,
  glass "Continue with email" and "Continue with Google"; with the real backend
  (`USE_MOCK=false`) these show a "Coming soon" toast until the backend supports them.
- Code screen: 6 boxes, glass number keypad, auto-advance, paste support, resend countdown
  (60 s). Wrong code: try again. Expired code: "Resend code" at once. Too many tries (429):
  shows the wait and pauses the keypad.
- Home: greeting with nickname, "Given this year" card with Give now, families helped, active
  pledges, "The circle this week".
- Give: big editable amount, chips 500 / 1,000 / 2,500 / Custom, "Where it goes" (Anywhere in
  the circle, Food, Power, School, Health, A campaign) opening a picker screen, Give
  anonymously switch, Make it monthly switch, "Give KSh X" -> backend returns Paystack
  checkout URL -> open it in an in-app browser -> on return verify -> Processing -> Success
  (tick, share) or Failed (try again). "Secure checkout by Paystack".
- Receipts list and receipt detail; Manage monthly giving (change amount, pause, cancel).
- Pledges: list, create, detail. Campaigns: list, detail (goal progress), give to campaign.
- Impact: my total, families helped, breakdown by category (simple chart), circle stats (the
  circle's total donated comes from the donor-only `GET /stats/donated`),
  recognition levels/badges, option to show nickname and gift total on the web
  leaderboard (never on the ledger), share my impact.
- Me: nickname, email, receipts, monthly giving, settings, help, sign out.

### I need help

- Sign in: nickname + phone number with Kenya flag and +254 -> 6-digit SMS code (same code
  screen) -> short registration questions, one per screen (area in Nairobi, household size,
  main need, consent) -> "Your limits" (what they can ask for and how often).
- Home: greeting, current request status card, "You've been helped with KSh X" glass card
  (counts up; only their own paid or fulfilled requests), "Ask for help" tiles: Food, Power,
  School, Health. No ledger link or circle-wide figure on any "I need help" screen.
- Ask for Food: choose bundle (food or hygiene), household size, choose pickup locker ->
  review.
- Ask for Power: KPLC meter number, amount, meter or bill photo -> review.
- Ask for School: school name, admission number, amount, fee statement photo -> review.
- Ask for Health: hospital name, invoice number, amount, bill photo -> review.
- Review and submit -> Sent (tick).
- Requests list; Request status timeline (Sent -> Checking -> Approved -> Paid/Ready); Token
  received (large token, meter, amount, Copy); Declined (reason, what next, helplines).
- Pickups: locker name and location, big PIN, QR code, expiry countdown, how to collect.
- Helplines screen (including crisis / mental health support lines in Kenya, tap to call).
- Me: nickname, masked phone, change phone, settings, help, sign out.

## Structure

- `lib/app`: theme, routes, app state
- `lib/core`: api, models, storage, validation, config
- `lib/widgets`: glass card, background blobs, buttons with states, navbar, code input +
  keypad, phone field with flag, skeleton, toast, empty/error states
- `lib/features/<area>/...`

App name "Mutual Circle". Android `applicationId` = `com.mutualcircle.app`; iOS bundle id =
`com.mutualcircle.app`.

## Definition of done

- `flutter analyze` clean (no errors, no warnings).
- Widget tests for the key widgets plus an app start smoke test pass (`flutter test`).
- `flutter build apk --debug` succeeds.
