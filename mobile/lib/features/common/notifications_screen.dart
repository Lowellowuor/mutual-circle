import 'package:material_ui/material_ui.dart';

import '../../app/app_state.dart';
import '../../app/theme/app_theme.dart';
import '../../app/theme/colors.dart';
import '../../core/format/format.dart';
import '../../core/models/stats.dart';
import '../../widgets/app_scaffold.dart';
import '../../widgets/glass.dart';
import '../../widgets/motion.dart';
import '../../widgets/state_views.dart';

class NotificationsScreen extends StatelessWidget {
  const NotificationsScreen({super.key});

  Future<List<AppNotification>> _load(BuildContext context) async {
    final app = context.app;
    final list = await app.api.listNotifications();
    if (list.any((n) => !n.read)) {
      // Mark as read in the background; the dots stay for this visit.
      app.api.markAllNotificationsRead().then((_) => app.setUnread(0)).ignore();
    }
    return list;
  }

  @override
  Widget build(BuildContext context) {
    return AppScaffold(
      blobs: 0,
      body: Loader<List<AppNotification>>(
        load: () => _load(context),
        isEmpty: (l) => l.isEmpty,
        empty: (_, _) => const EmptyState(
          icon: Icons.notifications_none_rounded,
          title: 'All quiet',
          message: 'Updates about your gifts and requests show here.',
        ),
        header: const [PageTitle('Notifications.'), SizedBox(height: 24)],
        builder: (context, list, _) => [
          for (var i = 0; i < list.length; i++) ...[
            FadeUp(
              index: i,
              child: _Item(n: list[i]),
            ),
            const SizedBox(height: 12),
          ],
        ],
      ),
    );
  }
}

class _Item extends StatelessWidget {
  const _Item({required this.n});

  final AppNotification n;

  @override
  Widget build(BuildContext context) {
    return Semantics(
      label: '${n.read ? '' : 'New. '}${n.title}. ${n.body}. ${Fmt.ago(n.createdAt)}',
      excludeSemantics: true,
      child: GlassCard(
        padding: const EdgeInsets.all(16),
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            IconBubble(n.kind.icon),
            const SizedBox(width: 14),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    children: [
                      Expanded(child: Text(n.title, style: context.text.titleMedium)),
                      if (!n.read)
                        Container(
                          width: 9,
                          height: 9,
                          decoration: const BoxDecoration(
                            color: AppColors.vivid,
                            shape: BoxShape.circle,
                          ),
                        ),
                    ],
                  ),
                  const SizedBox(height: 4),
                  Text(n.body, style: context.text.bodyMedium),
                  const SizedBox(height: 6),
                  Text(Fmt.ago(n.createdAt), style: context.text.labelSmall),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }
}
