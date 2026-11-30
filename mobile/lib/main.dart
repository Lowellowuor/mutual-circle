import 'package:material_ui/material_ui.dart';

import 'app/app.dart';
import 'app/app_state.dart';
import 'core/api/api.dart';
import 'core/api/http_api.dart';
import 'core/api/mock_api.dart';
import 'core/config.dart';
import 'core/storage/prefs.dart';
import 'core/storage/session_store.dart';

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  final prefs = await Prefs.load();

  AppState? state;
  final Api api;
  try {
    api = AppConfig.useMock ? MockApi() : HttpApi(onUnauthorized: () => state?.sessionExpired());
  } on StateError catch (e) {
    runApp(ConfigErrorApp(message: e.message));
    return;
  }
  state = AppState(api: api, sessions: SecureSessionStore(), prefs: prefs);
  runApp(MutualCircleApp(state: state));
}
