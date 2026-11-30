# Mutual Circle (mobile)

Flutter app for Android and iOS. Spec: `docs/APP_SPEC.md`. Backend contract:
`docs/BACKEND_NEEDS.md`. Working rules: the HARD RULES file in this folder.

## Run

Demo mode (sample data, no backend needed). The demo sign-in code is **246810**:

```sh
flutter pub get
flutter run
```

Against a real backend:

```sh
flutter run --dart-define=USE_MOCK=false --dart-define=API_BASE_URL=https://api.example.org
```

`API_BASE_URL` must be https. Plain http is accepted only in debug builds and only for
`localhost`, `127.0.0.1` or `10.0.2.2` (the Android emulator's address for your computer).

## On your phone over USB

Android:

1. On the phone: Settings > About phone > tap "Build number" 7 times. Then Settings > System >
   Developer options > turn on "USB debugging".
2. Plug the phone in and accept the "Allow USB debugging?" prompt.
3. `flutter devices` should list it. Then `flutter run` (add `--release` for full speed).

iPhone (needs a Mac with Xcode):

1. Plug in the iPhone, trust the computer, and turn on Developer Mode
   (Settings > Privacy & Security > Developer Mode).
2. `open ios/Runner.xcworkspace`, select the Runner target > Signing & Capabilities, and pick
   your team (bundle id `com.mutualcircle.app`).
3. `flutter run`.

## Checks

```sh
flutter analyze
flutter test
flutter build apk --debug
```

## Layout

- `lib/app`: theme, routes (page transition with swipe-back), app state
- `lib/core`: api (`Api`, `MockApi`, `HttpApi`), models, storage, validation, config
- `lib/widgets`: glass surfaces, blobs, buttons with states, navbar, code input + keypad,
  phone field, skeletons, toasts, empty and error states
- `lib/features/<area>`: screens

Fonts: Poppins (SIL Open Font License, `assets/fonts/OFL.txt`), bundled in the app.
