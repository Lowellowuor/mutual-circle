import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:mutual_circle/app/app_state.dart';
import 'package:mutual_circle/app/theme/app_theme.dart';
import 'package:mutual_circle/core/api/mock_api.dart';
import 'package:mutual_circle/core/models/account.dart';
import 'package:mutual_circle/core/models/category.dart';
import 'package:mutual_circle/core/models/giving.dart';
import 'package:mutual_circle/core/models/help_request.dart';
import 'package:mutual_circle/core/storage/session_store.dart';
import 'package:mutual_circle/features/auth/donor_join_screen.dart';
import 'package:mutual_circle/features/auth/requester_sign_in_screen.dart';
import 'package:mutual_circle/features/common/help_screen.dart';
import 'package:mutual_circle/features/common/helplines_screen.dart';
import 'package:mutual_circle/features/common/ledger_screen.dart';
import 'package:mutual_circle/features/common/notifications_screen.dart';
import 'package:mutual_circle/features/common/privacy_screen.dart';
import 'package:mutual_circle/features/common/settings_screen.dart';
import 'package:mutual_circle/features/donor/campaigns/campaigns_screen.dart';
import 'package:mutual_circle/features/donor/donor_shell.dart';
import 'package:mutual_circle/features/donor/give/give_screen.dart';
import 'package:mutual_circle/features/donor/give/payment_screen.dart';
import 'package:mutual_circle/features/donor/give/where_screen.dart';
import 'package:mutual_circle/features/donor/impact/impact_screen.dart';
import 'package:mutual_circle/features/donor/me/donor_me_screen.dart';
import 'package:mutual_circle/features/donor/monthly/monthly_screen.dart';
import 'package:mutual_circle/features/donor/pledges/pledge_create_screen.dart';
import 'package:mutual_circle/features/donor/pledges/pledges_screen.dart';
import 'package:mutual_circle/features/donor/receipts/receipts_screen.dart';
import 'package:mutual_circle/features/requester/ask/ask_bill_screen.dart';
import 'package:mutual_circle/features/requester/ask/ask_food_screen.dart';
import 'package:mutual_circle/features/requester/ask/ask_power_screen.dart';
import 'package:mutual_circle/features/requester/ask/photo_field.dart';
import 'package:mutual_circle/features/requester/ask/review_screen.dart';
import 'package:mutual_circle/features/requester/limits_screen.dart';
import 'package:mutual_circle/features/requester/me/change_phone_screen.dart';
import 'package:mutual_circle/features/requester/pickups/pickup_detail_screen.dart';
import 'package:mutual_circle/features/requester/register/registration_screen.dart';
import 'package:mutual_circle/features/requester/requester_shell.dart';
import 'package:mutual_circle/features/requester/requests/declined_screen.dart';
import 'package:mutual_circle/features/requester/requests/request_status_screen.dart';
import 'package:mutual_circle/features/requester/requests/requests_screen.dart';
import 'package:mutual_circle/features/requester/requests/token_screen.dart';
import 'package:mutual_circle/features/start/intro_screen.dart';
import 'package:mutual_circle/features/start/role_screen.dart';

import 'helpers.dart';

Future<AppState> signedIn(Role role) async {
  final s = await testState(prefs: {'intro_seen': true});
  await s.signIn(Session(token: role == Role.donor ? 'demo-donor-1' : 'demo-req-1', role: role));
  return s;
}

Future<void> pumpScreen(
  WidgetTester tester,
  AppState state,
  Widget screen, {
  bool dark = false,
}) async {
  usePhoneSize(tester);
  await tester.pumpWidget(
    AppScope(
      state: state,
      child: MaterialApp(
        theme: AppTheme.light(),
        darkTheme: AppTheme.dark(),
        themeMode: dark ? ThemeMode.dark : ThemeMode.light,
        home: screen,
      ),
    ),
  );
  for (var i = 0; i < 20; i++) {
    await tester.pump(const Duration(milliseconds: 100));
  }
}

final _now = DateTime.now();

final _paidPower = HelpRequest(
  id: 'rq-power',
  category: HelpCategory.power,
  status: RequestStatus.paid,
  createdAt: _now,
  amount: 500,
  reference: '37123456789',
  token: '48201937465029184736',
  units: '21.4 kWh',
  timeline: [TimelineStep(status: RequestStatus.sent, at: _now)],
);

final _declined = HelpRequest(
  id: 'rq-health',
  category: HelpCategory.health,
  status: RequestStatus.declined,
  createdAt: _now,
  amount: 18000,
  declineReason: 'Above the monthly limit.',
  timeline: const [],
);

/// A monthly gift that cannot be charged again (M-Pesa or bank).
class _ReminderApi extends MockApi {
  _ReminderApi() : super(latency: Duration.zero);

  @override
  Future<MonthlyPlan?> getMonthlyPlan() async => MonthlyPlan(
    amount: 1000,
    target: const GiveTarget.anywhere(),
    nextCharge: DateTime(2027, 1, 15),
    automatic: false,
  );
}

void main() {
  testWidgets('no donor is told that their nickname shows on the ledger', (tester) async {
    await pumpScreen(tester, await signedIn(Role.donor), const GiveScreen());
    expect(find.text('Left off the leaderboard'), findsOneWidget);
    await tester.ensureVisible(find.text('Give anonymously'));
    await tester.pump();
    await tester.tap(find.text('Give anonymously'));
    await tester.pump(const Duration(milliseconds: 300));
    expect(find.text('Counts if you join the leaderboard'), findsOneWidget);
    expect(find.textContaining('ledger'), findsNothing);
  });

  testWidgets('the ledger screen never shows who gave', (tester) async {
    await pumpScreen(tester, await signedIn(Role.donor), const LedgerScreen());
    expect(find.textContaining('Never a name.'), findsOneWidget);
    expect(find.textContaining('from '), findsNothing);
  });

  testWidgets('an M-Pesa monthly gift shows a reminder, not a payment', (tester) async {
    final s = AppState(
      api: _ReminderApi(),
      sessions: MemorySessionStore(),
      prefs: (await testState()).prefs,
    );
    await s.signIn(const Session(token: 'demo-donor-1', role: Role.donor));
    await pumpScreen(tester, s, const MonthlyScreen());
    expect(find.text('Next reminder'), findsOneWidget);
    expect(find.text('Next payment'), findsNothing);
  });

  final common = <String, Widget>{
    'intro': const IntroScreen(),
    'role': const RoleScreen(),
    'donor join': const DonorJoinScreen(),
    'requester sign-in': const RequesterSignInScreen(),
    'ledger': const LedgerScreen(),
    'help': const HelpScreen(),
    'privacy': const PrivacyScreen(),
    'settings': const SettingsScreen(),
    'helplines': const HelplinesScreen(),
  };

  final donor = <String, Widget>{
    'donor shell': const DonorShell(),
    'give': const GiveScreen(),
    'where': const WhereScreen(current: GiveTarget.anywhere()),
    'impact': const Scaffold(body: ImpactScreen()),
    'me': const Scaffold(body: DonorMeScreen()),
    'receipts': const ReceiptsScreen(),
    'monthly': const MonthlyScreen(),
    'pledges': const PledgesScreen(),
    'pledge create': const PledgeCreateScreen(),
    'campaigns': const CampaignsScreen(),
    'notifications': const NotificationsScreen(),
    'payment': PaymentScreen(
      checkout: CheckoutSession(
        reference: 'MC-1',
        checkoutUrl: Uri.parse('https://checkout.paystack.com/demo'),
        amount: 1000,
        isDemo: true,
      ),
      target: const GiveTarget.anywhere(),
    ),
  };

  final requester = <String, Widget>{
    'requester shell': const RequesterShell(),
    'registration': const RegistrationScreen(),
    'limits': const LimitsScreen(afterRegistration: true),
    'ask food': const AskFoodScreen(),
    'ask power': const AskPowerScreen(),
    'ask school': const AskBillScreen(category: HelpCategory.school),
    'ask health': const AskBillScreen(category: HelpCategory.health),
    'review': ReviewScreen(
      draft: RequestDraft(HelpCategory.power)
        ..meter = '37123456789'
        ..amount = 500,
    ),
    'requests': const RequestsScreen(),
    'status': RequestStatusScreen(request: _paidPower),
    'token': TokenScreen(request: _paidPower),
    'declined': DeclinedScreen(request: _declined),
    'pickup': const PickupDetailScreen(pickupId: 'pk-1'),
    'change phone': const ChangePhoneScreen(),
  };

  for (final dark in [false, true]) {
    final mode = dark ? 'dark' : 'light';
    for (final e in common.entries) {
      testWidgets('${e.key} renders ($mode)', (tester) async {
        await pumpScreen(tester, await testState(prefs: {'intro_seen': true}), e.value, dark: dark);
      });
    }
    for (final e in donor.entries) {
      testWidgets('donor: ${e.key} renders ($mode)', (tester) async {
        await pumpScreen(tester, await signedIn(Role.donor), e.value, dark: dark);
      });
    }
    for (final e in requester.entries) {
      testWidgets('requester: ${e.key} renders ($mode)', (tester) async {
        await pumpScreen(tester, await signedIn(Role.requester), e.value, dark: dark);
      });
    }
  }

  testWidgets('requester asks for power end to end', (tester) async {
    final state = await signedIn(Role.requester);
    await pumpScreen(tester, state, const AskPowerScreen());
    await tester.enterText(find.byType(TextField).at(0), '37123456789');
    await tester.enterText(find.byType(TextField).at(1), '500');
    tester.widget<PhotoField>(find.byType(PhotoField)).onChanged('assets/fonts/OFL.txt');
    await tester.pump();
    await tester.tap(find.text('Review'));
    for (var i = 0; i < 10; i++) {
      await tester.pump(const Duration(milliseconds: 100));
    }
    expect(find.text('Check it.'), findsOneWidget);
    await tester.tap(find.text('Send request'));
    for (var i = 0; i < 30; i++) {
      await tester.pump(const Duration(milliseconds: 100));
    }
    expect(find.text('Sent.'), findsOneWidget);
    final list = await state.api.listRequests();
    expect(list.first.reference, '37123456789');
    expect(list.first.amount, 500);
  });

  testWidgets('power form rejects a short meter number', (tester) async {
    await pumpScreen(tester, await signedIn(Role.requester), const AskPowerScreen());
    await tester.enterText(find.byType(TextField).at(0), '3712345');
    await tester.enterText(find.byType(TextField).at(1), '500');
    await tester.tap(find.text('Review'));
    await tester.pump(const Duration(milliseconds: 300));
    expect(find.text('KPLC meter numbers have 11 digits.'), findsOneWidget);
    expect(find.text('Check it.'), findsNothing);
  });
}
