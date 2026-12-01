import 'package:material_ui/material_ui.dart';

import '../features/start/role_screen.dart';
import '../features/start/splash_screen.dart';
import '../widgets/toast.dart';
import 'app_state.dart';
import 'routes.dart';
import 'theme/app_theme.dart';

final rootNavigatorKey = GlobalKey<NavigatorState>();

class MutualCircleApp extends StatefulWidget {
  const MutualCircleApp({super.key, required this.state});

  final AppState state;

  @override
  State<MutualCircleApp> createState() => _MutualCircleAppState();
}

class _MutualCircleAppState extends State<MutualCircleApp> {
  @override
  void initState() {
    super.initState();
    widget.state.onSessionExpired = _onExpired;
  }

  void _onExpired() {
    final nav = rootNavigatorKey.currentState;
    if (nav == null) return;
    nav.pushAndRemoveUntil(AppRoute<void>(builder: (_) => const RoleScreen()), (_) => false);
    final ctx = rootNavigatorKey.currentContext;
    if (ctx != null) {
      showToast(ctx, 'Your session ended. Please sign in again.', kind: ToastKind.info);
    }
  }

  @override
  Widget build(BuildContext context) {
    return AppScope(
      state: widget.state,
      child: ListenableBuilder(
        listenable: widget.state,
        builder: (context, _) => MaterialApp(
          title: 'Mutual Circle',
          debugShowCheckedModeBanner: false,
          navigatorKey: rootNavigatorKey,
          theme: AppTheme.light(),
          darkTheme: AppTheme.dark(),
          themeMode: widget.state.themeMode,
          themeAnimationDuration: const Duration(milliseconds: 350),
          scrollBehavior: const _AppScrollBehavior(),
          builder: (context, child) {
            final mq = MediaQuery.of(context);
            // Respect large text, but keep layouts intact.
            return MediaQuery(
              data: mq.copyWith(textScaler: mq.textScaler.clamp(maxScaleFactor: 1.3)),
              child: child!,
            );
          },
          onGenerateRoute: (s) => AppRoute<void>(builder: (_) => const SplashScreen(), settings: s),
        ),
      ),
    );
  }
}

class _AppScrollBehavior extends ScrollBehavior {
  const _AppScrollBehavior();

  @override
  ScrollPhysics getScrollPhysics(BuildContext context) =>
      const BouncingScrollPhysics(parent: AlwaysScrollableScrollPhysics());

  @override
  Widget buildOverscrollIndicator(BuildContext context, Widget child, ScrollableDetails details) =>
      child;
}

/// Shown when the build has no valid API_BASE_URL.
class ConfigErrorApp extends StatelessWidget {
  const ConfigErrorApp({super.key, required this.message});

  final String message;

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      debugShowCheckedModeBanner: false,
      theme: AppTheme.light(),
      home: Scaffold(
        body: Center(
          child: Padding(
            padding: const EdgeInsets.all(32),
            child: Text('This build is not set up.\n$message', textAlign: TextAlign.center),
          ),
        ),
      ),
    );
  }
}
