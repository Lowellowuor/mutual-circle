import 'package:material_ui/material_ui.dart';

import '../../app/app_state.dart';
import '../../app/routes.dart';
import '../../app/theme/app_theme.dart';
import '../../core/api/api.dart';
import '../../widgets/glass.dart';
import '../../widgets/motion.dart';
import 'notifications_screen.dart';

/// "Hi, Kijani" with a short line and the notifications bell.
class GreetingHeader extends StatelessWidget {
  const GreetingHeader({super.key, required this.line});

  final String line;

  static String _hello() {
    final h = DateTime.now().hour;
    if (h < 12) return 'Good morning';
    if (h < 17) return 'Good afternoon';
    return 'Good evening';
  }

  @override
  Widget build(BuildContext context) {
    final app = AppScope.of(context);
    final name = app.nickname;
    return FadeUp(
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(_hello(), style: context.text.bodyMedium),
                const SizedBox(height: 2),
                Semantics(
                  header: true,
                  child: Text(
                    name.isEmpty ? 'Hello.' : '$name.',
                    style: context.text.displaySmall,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                  ),
                ),
                const SizedBox(height: 6),
                Text(line, style: context.text.bodyMedium),
              ],
            ),
          ),
          const SizedBox(width: 12),
          GlassIconButton(
            icon: Icons.notifications_none_rounded,
            semanticLabel: app.unread > 0 ? 'Notifications, ${app.unread} new' : 'Notifications',
            badge: app.unread > 0,
            size: 48,
            onTap: () => context.push(const NotificationsScreen()),
          ),
        ],
      ),
    );
  }
}

/// Refreshes the unread badge in the background; errors are ignored.
void refreshUnread(AppState app) {
  if (!app.notificationsOn) {
    app.setUnread(0);
    return;
  }
  app.api.listNotifications().then((l) => app.setUnread(l.where((n) => !n.read).length)).catchError(
    (Object e) {
      if (e is! ApiException) throw e;
    },
  );
}
