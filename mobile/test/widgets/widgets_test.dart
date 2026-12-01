import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:mutual_circle/core/api/api.dart';
import 'package:mutual_circle/widgets/animated_tick.dart';
import 'package:mutual_circle/widgets/buttons.dart';
import 'package:mutual_circle/widgets/code_input.dart';
import 'package:mutual_circle/widgets/fields.dart';
import 'package:mutual_circle/widgets/glass.dart';
import 'package:mutual_circle/widgets/glass_navbar.dart';
import 'package:mutual_circle/widgets/number_keypad.dart';
import 'package:mutual_circle/widgets/state_views.dart';

import '../helpers.dart';

void main() {
  group('AppButton', () {
    testWidgets('plain tap calls onTap', (tester) async {
      var taps = 0;
      await pumpInApp(tester, AppButton(label: 'Go', icon: Icons.add, onTap: () => taps++));
      expect(find.text('Go'), findsOneWidget);
      expect(find.byIcon(Icons.add), findsOneWidget);
      await tester.tap(find.text('Go'));
      await tester.pump(const Duration(milliseconds: 300));
      expect(taps, 1);
    });

    testWidgets('async: loading spinner, then tick, then onDone', (tester) async {
      var done = false;
      await pumpInApp(
        tester,
        AppButton(
          label: 'Send',
          onAsync: () async {
            await Future<void>.delayed(const Duration(milliseconds: 500));
            return true;
          },
          onDone: () => done = true,
        ),
      );
      await tester.tap(find.text('Send'));
      await tester.pump(const Duration(milliseconds: 100));
      expect(find.byType(CircularProgressIndicator), findsOneWidget);
      await tester.pump(const Duration(milliseconds: 500));
      await tester.pump(const Duration(milliseconds: 100));
      expect(find.byType(AnimatedTick), findsOneWidget);
      expect(done, isFalse);
      await tester.pump(const Duration(milliseconds: 800));
      expect(done, isTrue);
      await tester.pump(const Duration(milliseconds: 600));
      expect(find.text('Send'), findsOneWidget);
    });

    testWidgets('validate false blocks the action', (tester) async {
      var called = false;
      await pumpInApp(
        tester,
        AppButton(label: 'Save', validate: () => false, onAsync: () async => called = true),
      );
      await tester.tap(find.text('Save'));
      await tester.pump(const Duration(milliseconds: 500));
      expect(called, isFalse);
      expect(find.byType(CircularProgressIndicator), findsNothing);
    });

    testWidgets('error returns to idle and shows a toast', (tester) async {
      await pumpInApp(
        tester,
        AppButton(
          label: 'Pay',
          onAsync: () async => throw const ApiException(ApiErrorKind.offline),
        ),
      );
      await tester.tap(find.text('Pay'));
      await tester.pump(const Duration(milliseconds: 100));
      await tester.pump(const Duration(milliseconds: 400));
      expect(find.text('Pay'), findsOneWidget);
      expect(find.text('No internet. Check your connection.'), findsOneWidget);
      await tester.pump(const Duration(seconds: 4));
    });

    testWidgets('disabled when no handler', (tester) async {
      await pumpInApp(tester, const AppButton(label: 'Nope'));
      expect(
        tester.getSemantics(find.bySemanticsLabel('Nope')),
        isSemantics(label: 'Nope', isButton: true, isEnabled: false),
      );
    });
  });

  group('Code input and keypad', () {
    testWidgets('keypad digits and backspace', (tester) async {
      var code = '';
      await pumpInApp(
        tester,
        StatefulBuilder(
          builder: (context, setState) => SingleChildScrollView(
            child: Column(
              children: [
                CodeInput(value: code),
                NumberKeypad(
                  onDigit: (d) => setState(() => code += d),
                  onBackspace: () => setState(() => code = code.substring(0, code.length - 1)),
                ),
              ],
            ),
          ),
        ),
      );
      for (final d in ['1', '2', '3']) {
        await tester.tap(find.bySemanticsLabel(d).last);
        await tester.pump(const Duration(milliseconds: 250));
      }
      expect(code, '123');
      await tester.tap(find.bySemanticsLabel('Delete'));
      await tester.pump(const Duration(milliseconds: 250));
      expect(code, '12');
      expect(find.bySemanticsLabel(RegExp(r'^Code, 2 of 6 digits entered')), findsOneWidget);
    });
  });

  group('PhoneField', () {
    testWidgets('shows flag and +254 and groups digits', (tester) async {
      final c = TextEditingController();
      addTearDown(c.dispose);
      await pumpInApp(tester, PhoneField(controller: c));
      expect(find.text('+254'), findsOneWidget);
      expect(find.byType(KenyaFlag), findsOneWidget);
      await tester.enterText(find.byType(TextField), '712345678999');
      await tester.pump();
      expect(c.text, '712 345 678');
    });
  });

  group('GlassNavBar', () {
    testWidgets('tapping a tab reports its index', (tester) async {
      int? picked;
      await pumpInApp(
        tester,
        SizedBox(
          width: 400,
          child: GlassNavBar(
            items: const [
              NavItem('Home', Icons.home_outlined, Icons.home_rounded),
              NavItem('Give', Icons.favorite_outline, Icons.favorite),
              NavItem('Me', Icons.person_outline, Icons.person),
            ],
            index: 0,
            onChanged: (i) => picked = i,
          ),
        ),
      );
      await tester.tap(find.text('Give'));
      expect(picked, 1);
      picked = null;
      await tester.tap(find.text('Home'));
      expect(picked, isNull, reason: 'tapping the active tab does nothing');
    });
  });

  group('States', () {
    testWidgets('offline error shows No internet with retry', (tester) async {
      var retried = false;
      await pumpInApp(
        tester,
        SingleChildScrollView(
          child: ErrorState(
            error: const ApiException(ApiErrorKind.offline),
            onRetry: () => retried = true,
          ),
        ),
      );
      expect(find.text('No internet'), findsOneWidget);
      await tester.tap(find.text('Try again'));
      await tester.pump(const Duration(milliseconds: 300));
      expect(retried, isTrue);
    });

    testWidgets('glass card renders with blur', (tester) async {
      await pumpInApp(tester, const GlassCard(child: Text('Hi')));
      expect(find.text('Hi'), findsOneWidget);
      expect(find.byType(BackdropFilter), findsOneWidget);
    });
  });
}
