import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:mutual_circle/app/app_state.dart';
import 'package:mutual_circle/app/theme/app_theme.dart';
import 'package:mutual_circle/core/api/mock_api.dart';
import 'package:mutual_circle/core/storage/prefs.dart';
import 'package:mutual_circle/core/storage/session_store.dart';
import 'package:shared_preferences/shared_preferences.dart';

/// App state on sample data with no delays and in-memory storage.
Future<AppState> testState({Map<String, Object> prefs = const {}}) async {
  SharedPreferences.setMockInitialValues(prefs);
  return AppState(
    api: MockApi(latency: Duration.zero),
    sessions: MemorySessionStore(),
    prefs: await Prefs.load(),
  );
}

/// Wraps [child] in the app theme and state so a single widget can be tested.
Future<void> pumpInApp(WidgetTester tester, Widget child, {AppState? state}) async {
  final s = state ?? await testState();
  await tester.pumpWidget(
    AppScope(
      state: s,
      child: MaterialApp(
        theme: AppTheme.light(),
        home: Scaffold(
          body: Center(
            child: Padding(padding: const EdgeInsets.all(20), child: child),
          ),
        ),
      ),
    ),
  );
}

/// Use an iPhone-sized screen (390 x 844 points).
void usePhoneSize(WidgetTester tester) {
  tester.view.physicalSize = const Size(1170, 2532);
  tester.view.devicePixelRatio = 3;
  addTearDown(tester.view.reset);
}
