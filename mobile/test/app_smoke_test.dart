import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:mutual_circle/app/app.dart';
import 'package:mutual_circle/core/api/mock_data.dart';

import 'helpers.dart';

Future<void> settle(WidgetTester tester, [int ms = 1200]) async {
  for (var i = 0; i < ms ~/ 100; i++) {
    await tester.pump(const Duration(milliseconds: 100));
  }
}

void main() {
  testWidgets('first launch: splash, intro, role screen', (tester) async {
    usePhoneSize(tester);
    final state = await testState();
    await tester.pumpWidget(MutualCircleApp(state: state));
    expect(find.text('Mutual Circle'), findsOneWidget);

    await settle(tester, 2000);
    expect(find.text('Give into one circle.'), findsOneWidget);

    await tester.tap(find.text('Skip'));
    await settle(tester);
    expect(find.text('Who are you today?'), findsOneWidget);
    expect(find.text('I want to give'), findsOneWidget);
    expect(find.text('I need help'), findsOneWidget);
    expect(state.introSeen, isTrue);
  });

  testWidgets('donor signs in with email and lands on Home', (tester) async {
    usePhoneSize(tester);
    final state = await testState(prefs: {'intro_seen': true});
    await tester.pumpWidget(MutualCircleApp(state: state));
    await settle(tester, 2000);
    expect(find.text('Who are you today?'), findsOneWidget);

    await tester.tap(find.text('I want to give'));
    await settle(tester);
    await tester.tap(find.text('Continue with email'));
    await settle(tester);

    await tester.enterText(find.byType(TextField).at(0), 'Kijani');
    await tester.enterText(find.byType(TextField).at(1), 'kijani@example.com');
    await tester.tap(find.text('Send code'));
    await settle(tester, 1500);

    expect(find.text('Check your email.'), findsOneWidget);
    for (final d in MockData.demoCode.split('')) {
      await tester.tap(find.bySemanticsLabel(d).last);
      await tester.pump(const Duration(milliseconds: 120));
    }
    await settle(tester, 2500);

    expect(state.signedIn, isTrue);
    expect(find.text('Kijani.'), findsOneWidget);
    expect(find.text('Given this year'), findsOneWidget);
    expect(find.text('Give now'), findsOneWidget);
  });

  testWidgets('dark mode setting is applied and remembered', (tester) async {
    final state = await testState(prefs: {'intro_seen': true});
    await tester.pumpWidget(MutualCircleApp(state: state));
    await settle(tester, 2000);
    await state.setThemeMode(ThemeMode.dark);
    await settle(tester, 500);
    final app = tester.widget<MaterialApp>(find.byType(MaterialApp));
    expect(app.themeMode, ThemeMode.dark);
    expect(state.prefs.themeMode, ThemeMode.dark);
  });
}
