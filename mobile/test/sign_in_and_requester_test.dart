import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:mutual_circle/app/app.dart';
import 'package:mutual_circle/app/app_state.dart';
import 'package:mutual_circle/app/theme/app_theme.dart';
import 'package:mutual_circle/core/api/api.dart';
import 'package:mutual_circle/core/api/mock_api.dart';
import 'package:mutual_circle/core/api/mock_data.dart';
import 'package:mutual_circle/core/models/account.dart';
import 'package:mutual_circle/core/models/category.dart';
import 'package:mutual_circle/core/models/help_request.dart';
import 'package:mutual_circle/core/storage/prefs.dart';
import 'package:mutual_circle/core/storage/session_store.dart';
import 'package:mutual_circle/features/auth/code_screen.dart';
import 'package:mutual_circle/features/auth/donor_join_screen.dart';
import 'package:mutual_circle/features/auth/requester_sign_in_screen.dart';
import 'package:mutual_circle/features/donor/me/donor_me_screen.dart';
import 'package:mutual_circle/features/requester/ask/ask_power_screen.dart';
import 'package:mutual_circle/features/requester/ask/photo_field.dart';
import 'package:mutual_circle/features/requester/ask/review_screen.dart';
import 'package:mutual_circle/features/requester/home/requester_home_screen.dart';
import 'package:mutual_circle/features/requester/me/requester_me_screen.dart';
import 'package:mutual_circle/features/requester/requester_shell.dart';
import 'package:mutual_circle/widgets/buttons.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'helpers.dart';

/// Sample data, but behaving like the real backend (USE_MOCK=false).
class _LiveLikeApi extends MockApi {
  _LiveLikeApi() : super(latency: Duration.zero);

  @override
  bool get isDemo => false;
}

/// Records sign-out so the order "revoke, then clear storage" can be checked.
class _RecordingApi extends MockApi {
  _RecordingApi(this.store) : super(latency: Duration.zero);

  final SessionStore store;
  bool signedOut = false;
  bool storageHeldSessionAtSignOut = false;

  @override
  Future<void> signOut() async {
    storageHeldSessionAtSignOut = await store.read() != null;
    signedOut = true;
    await super.signOut();
  }
}

/// More paid requests than the list returns.
class _LongHistoryApi extends MockApi {
  _LongHistoryApi() : super(latency: Duration.zero);

  @override
  Future<int> getHelpedTotal() async => 98765;
}

/// Like the real backend, the account starts with no nickname.
class _NicknameApi extends MockApi {
  _NicknameApi() : super(latency: Duration.zero);

  String? saved;

  @override
  Future<RequesterProfile> getRequesterProfile() async =>
      RequesterProfile(nickname: saved ?? '', phoneLocal: '712678');

  @override
  Future<RequesterProfile> requesterSetNickname(String nickname) async {
    saved = nickname;
    return getRequesterProfile();
  }
}

Future<void> settle(WidgetTester tester, [int ms = 1200]) async {
  for (var i = 0; i < ms ~/ 100; i++) {
    await tester.pump(const Duration(milliseconds: 100));
  }
}

Future<AppState> stateWith(Api api, {SessionStore? store}) async {
  SharedPreferences.setMockInitialValues({'intro_seen': true});
  return AppState(api: api, sessions: store ?? MemorySessionStore(), prefs: await Prefs.load());
}

Future<void> pumpScreen(WidgetTester tester, AppState state, Widget screen) async {
  usePhoneSize(tester);
  await tester.pumpWidget(
    AppScope(
      state: state,
      child: MaterialApp(theme: AppTheme.light(), home: screen),
    ),
  );
  await settle(tester);
}

Future<void> typeCode(WidgetTester tester, String code) async {
  for (final d in code.split('')) {
    await tester.tap(find.bySemanticsLabel(d).last);
    await tester.pump(const Duration(milliseconds: 120));
  }
}

HelpRequest _req(String id, RequestStatus status, int? amount) => HelpRequest(
  id: id,
  category: HelpCategory.power,
  status: status,
  createdAt: DateTime(2026, 12, 1),
  amount: amount,
  timeline: const [],
);

void main() {
  group('Join the circle', () {
    testWidgets('phone is the first, main option; email and Google are glass below', (
      tester,
    ) async {
      await pumpScreen(tester, await testState(), const DonorJoinScreen());

      final phone = tester.widget<AppButton>(find.byKey(const ValueKey('join-phone')));
      final email = tester.widget<AppButton>(find.byKey(const ValueKey('join-email')));
      final google = tester.widget<AppButton>(find.byKey(const ValueKey('join-google')));
      expect(phone.label, 'Continue with phone');
      expect(phone.tone, ButtonTone.primary);
      expect(phone.icon, Icons.phone_iphone_rounded);
      expect(email.tone, ButtonTone.secondary);
      expect(google.tone, ButtonTone.secondary);

      final yPhone = tester.getTopLeft(find.byKey(const ValueKey('join-phone'))).dy;
      final yEmail = tester.getTopLeft(find.byKey(const ValueKey('join-email'))).dy;
      final yGoogle = tester.getTopLeft(find.byKey(const ValueKey('join-google'))).dy;
      expect(yPhone, lessThan(yEmail));
      expect(yEmail, lessThan(yGoogle));
    });

    testWidgets('with the real backend, email and Google show "Coming soon"', (tester) async {
      final state = await stateWith(_LiveLikeApi());
      await pumpScreen(tester, state, const DonorJoinScreen());

      await tester.tap(find.text('Continue with email'));
      await settle(tester, 400);
      expect(find.text('Coming soon'), findsOneWidget);
      expect(find.text('Check your email.'), findsNothing);
      await settle(tester, 3500);

      await tester.tap(find.text('Continue with Google'));
      await settle(tester, 400);
      expect(find.text('Coming soon'), findsOneWidget);
      expect(state.signedIn, isFalse);
      await settle(tester, 3500);
    });

    testWidgets('donor signs in with phone and code and lands on Home', (tester) async {
      usePhoneSize(tester);
      final state = await testState(prefs: {'intro_seen': true});
      await tester.pumpWidget(MutualCircleApp(state: state));
      await settle(tester, 2000);

      await tester.tap(find.text('I want to give'));
      await settle(tester);
      await tester.tap(find.text('Continue with phone'));
      await settle(tester);

      // Shared phone screen: nickname, Kenya flag and +254.
      expect(find.text('+254'), findsOneWidget);
      await tester.enterText(find.byType(TextField).at(0), 'Amani');
      await tester.enterText(find.byType(TextField).at(1), '712345678');
      await tester.tap(find.text('Send code'));
      await settle(tester, 1500);

      // Shared code screen, with the masked number.
      expect(find.byType(CodeScreen), findsOneWidget);
      expect(find.text('Check your messages.'), findsOneWidget);
      expect(find.textContaining('712 ••• 678'), findsOneWidget);
      await typeCode(tester, MockData.demoCode);
      await settle(tester, 2500);

      expect(state.signedIn, isTrue);
      expect(state.role, Role.donor);
      expect(state.donor?.nickname, 'Amani');
      expect(find.text('Given this year'), findsOneWidget);
    });
  });

  group('code screen', () {
    Future<void> pumpCode(
      WidgetTester tester,
      Future<Widget?> Function(String) onVerify, {
      Future<void> Function()? onResend,
    }) async {
      await pumpScreen(
        tester,
        await stateWith(_LiveLikeApi()),
        CodeScreen(
          title: 'Check your messages.',
          sentTo: '+254 712 ••• 678',
          onVerify: onVerify,
          onResend: onResend ?? () async {},
        ),
      );
    }

    testWidgets('wrong code: friendly message, can try again', (tester) async {
      var tries = 0;
      await pumpCode(tester, (_) async {
        tries++;
        throw const ApiException(ApiErrorKind.invalid, 'That code is not right.');
      });
      await typeCode(tester, '111111');
      await settle(tester, 400);
      expect(find.text('That code is not right.'), findsOneWidget);
      await settle(tester, 3500);
      await typeCode(tester, '222222');
      await settle(tester, 400);
      expect(tries, 2);
      await settle(tester, 3500);
    });

    testWidgets('expired code: says so and offers resend straight away', (tester) async {
      var resent = 0;
      await pumpCode(
        tester,
        (_) async => throw const ApiException(ApiErrorKind.codeExpired),
        onResend: () async => resent++,
      );
      expect(find.textContaining('Resend code in'), findsOneWidget);
      await typeCode(tester, '111111');
      await settle(tester, 400);
      expect(find.text('Code expired. Ask for a new one.'), findsOneWidget);
      expect(find.text('Resend code'), findsOneWidget);
      await settle(tester, 3500);
      await tester.tap(find.text('Resend code'));
      await settle(tester, 400);
      expect(resent, 1);
      expect(find.text('Code expired. Ask for a new one.'), findsNothing);
      await settle(tester, 3500);
    });

    testWidgets('429 lockout shows the wait and pauses the keypad', (tester) async {
      var tries = 0;
      await pumpCode(tester, (_) async {
        tries++;
        throw const ApiException(
          ApiErrorKind.rateLimited,
          'Too many tries.',
          Duration(seconds: 90),
        );
      });
      await typeCode(tester, '111111');
      await settle(tester, 400);
      expect(find.textContaining('Try again in 01:'), findsOneWidget);
      await typeCode(tester, '222222');
      await settle(tester, 400);
      expect(tries, 1, reason: 'no code is checked while locked');
      await settle(tester, 3500);
    });

    testWidgets('lockout without a wait locks the code until a new one is sent', (tester) async {
      await pumpCode(
        tester,
        (_) async => throw const ApiException(ApiErrorKind.rateLimited, 'Ask for a new code.'),
      );
      await typeCode(tester, '111111');
      await settle(tester, 400);
      expect(find.text('Code locked. Ask for a new one.'), findsOneWidget);
      await settle(tester, 3500);
    });
  });

  group('people asking for help see only their own money', () {
    test('helpedTotal counts only paid or fulfilled own requests', () {
      final list = [
        _req('a', RequestStatus.paid, 500),
        _req('b', RequestStatus.collected, 1200),
        _req('c', RequestStatus.sent, 9000),
        _req('d', RequestStatus.checking, 9000),
        _req('e', RequestStatus.approved, 9000),
        _req('f', RequestStatus.ready, 9000),
        _req('g', RequestStatus.declined, 9000),
        _req('h', RequestStatus.withdrawn, 9000),
        _req('i', RequestStatus.collected, null),
      ];
      expect(helpedTotal(list), 1700);
      expect(helpedTotal(const []), 0);
    });

    testWidgets('home shows "You\'ve been helped with" from own paid requests', (tester) async {
      final state = await testState(prefs: {'intro_seen': true});
      await state.signIn(const Session(token: 'demo-req-1', role: Role.requester));
      final expected = helpedTotal(await state.api.listRequests());
      expect(expected, greaterThan(0));

      await pumpScreen(tester, state, const Scaffold(body: RequesterHomeScreen()));
      expect(find.byType(HelpedCard), findsOneWidget);
      expect(find.text("You've been helped with"), findsOneWidget);
      await settle(tester, 1500);
      expect(find.text('KSh $expected'), findsOneWidget);
    });

    testWidgets('the helped total is the server\'s, not a sum of the recent list', (tester) async {
      final state = await stateWith(_LongHistoryApi());
      await state.signIn(const Session(token: 'demo-req-1', role: Role.requester));
      await pumpScreen(tester, state, const Scaffold(body: RequesterHomeScreen()));
      await settle(tester, 1500);
      expect(find.text('KSh 98,765'), findsOneWidget);
    });

    testWidgets('the nickname typed at sign-in is saved on the account', (tester) async {
      final api = _NicknameApi();
      final state = await stateWith(api);
      await pumpScreen(tester, state, const RequesterSignInScreen());
      await tester.enterText(find.byType(TextField).at(0), 'Amani');
      await tester.enterText(find.byType(TextField).at(1), '712345678');
      await tester.tap(find.text('Send code'));
      await settle(tester, 1500);
      await typeCode(tester, MockData.demoCode);
      await settle(tester, 2500);
      expect(api.saved, 'Amani');
      expect(state.requester?.nickname, 'Amani');
    });

    testWidgets('helped card counts up', (tester) async {
      await pumpInApp(tester, const HelpedCard(total: 5000));
      await tester.pump(const Duration(milliseconds: 100));
      expect(find.text('KSh 5,000'), findsNothing);
      await tester.pump(const Duration(milliseconds: 1500));
      expect(find.text('KSh 5,000'), findsOneWidget);
    });

    testWidgets('no public ledger link or circle figures on requester screens', (tester) async {
      final state = await testState(prefs: {'intro_seen': true});
      await state.signIn(const Session(token: 'demo-req-1', role: Role.requester));
      await pumpScreen(tester, state, const RequesterShell());
      expect(find.textContaining('ledger', findRichText: true), findsNothing);
      expect(find.textContaining('Ledger', findRichText: true), findsNothing);
      expect(find.text('The circle this week'), findsNothing);

      await pumpScreen(tester, state, const Scaffold(body: RequesterMeScreen()));
      expect(find.text('Public ledger'), findsNothing);
      expect(find.text('Sign out'), findsOneWidget);
    });

    testWidgets('donors keep the public ledger link', (tester) async {
      final state = await testState(prefs: {'intro_seen': true});
      await state.signIn(const Session(token: 'demo-donor-1', role: Role.donor));
      await pumpScreen(tester, state, const Scaffold(body: DonorMeScreen()));
      expect(find.text('Public ledger'), findsOneWidget);
    });
  });

  testWidgets('asking for power needs a photo, which goes with the request', (tester) async {
    final state = await testState(prefs: {'intro_seen': true});
    await state.signIn(const Session(token: 'demo-req-1', role: Role.requester));
    await pumpScreen(tester, state, const AskPowerScreen());
    await tester.enterText(find.byType(TextField).at(0), '37123456789');
    await tester.enterText(find.byType(TextField).at(1), '500');
    await tester.tap(find.text('Review'));
    await settle(tester, 600);
    expect(find.text('Add a photo so staff can check it.'), findsOneWidget);
    expect(find.byType(ReviewScreen), findsNothing);

    tester.widget<PhotoField>(find.byType(PhotoField)).onChanged('/tmp/meter.jpg');
    await settle(tester, 300);
    expect(find.text('Add a photo so staff can check it.'), findsNothing);
    await tester.tap(find.text('Review'));
    await settle(tester);
    final draft = tester.widget<ReviewScreen>(find.byType(ReviewScreen)).draft;
    expect((draft.meter, draft.amount, draft.photoPath), ('37123456789', 500, '/tmp/meter.jpg'));
    // The path is made up, so the preview cannot load it.
    tester.takeException();
  });

  testWidgets('Me > Sign out revokes the session, then clears storage', (tester) async {
    final store = MemorySessionStore();
    final api = _RecordingApi(store);
    final state = await stateWith(api, store: store);
    await state.signIn(const Session(token: 'demo-req-1', role: Role.requester));
    expect(await store.read(), isNotNull);

    await pumpScreen(tester, state, const Scaffold(body: RequesterMeScreen()));
    await tester.ensureVisible(find.text('Sign out'));
    await tester.tap(find.text('Sign out'));
    await settle(tester, 800);
    await tester.tap(find.text('Sign out').last);
    await settle(tester, 1500);

    expect(api.signedOut, isTrue);
    expect(api.storageHeldSessionAtSignOut, isTrue, reason: 'revoke runs before clearing');
    expect(await store.read(), isNull);
    expect(state.signedIn, isFalse);
  });
}
