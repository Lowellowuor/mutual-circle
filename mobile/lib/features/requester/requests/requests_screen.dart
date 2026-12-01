import 'package:material_ui/material_ui.dart';

import '../../../app/app_state.dart';
import '../../../app/routes.dart';
import '../../../core/format/format.dart';
import '../../../core/models/help_request.dart';
import '../../../widgets/app_scaffold.dart';
import '../../../widgets/motion.dart';
import '../../../widgets/state_views.dart';
import '../../../widgets/tab_shell.dart';
import '../../../widgets/tiles.dart';
import '../requester_shell.dart';
import 'request_status_screen.dart';
import 'status_style.dart';

class RequestsScreen extends StatelessWidget {
  const RequestsScreen({super.key, this.inTab = false});

  final bool inTab;

  @override
  Widget build(BuildContext context) {
    final loader = Loader<List<HelpRequest>>(
      padding: inTab ? tabPadding(context) : pagePadding,
      load: context.api.listRequests,
      isEmpty: (l) => l.isEmpty,
      empty: (context, _) => EmptyState(
        icon: Icons.receipt_long_outlined,
        title: 'No requests yet',
        message: 'When you ask for help, you can follow it here.',
        actionLabel: inTab ? 'Ask for help' : null,
        onAction: inTab ? () => goToTab(context, RequesterTab.home) : null,
      ),
      header: const [
        FadeUp(child: PageTitle('Requests.')),
        SizedBox(height: 24),
      ],
      builder: (context, list, reload) => [
        for (var i = 0; i < list.length; i++) ...[
          FadeUp(
            index: i,
            child: RequestTile(request: list[i], onReturn: reload),
          ),
          const SizedBox(height: 12),
        ],
      ],
    );
    return inTab ? loader : AppScaffold(blobs: 1, body: loader);
  }
}

class RequestTile extends StatelessWidget {
  const RequestTile({super.key, required this.request, this.onReturn});

  final HelpRequest request;
  final Future<void> Function()? onReturn;

  @override
  Widget build(BuildContext context) {
    final r = request;
    final s = StatusStyle.of(r.status);
    return GlassTile(
      icon: r.category.icon,
      title: r.displayTitle,
      subtitle: [if (r.amount != null) Fmt.ksh(r.amount!), Fmt.date(r.createdAt)].join(' · '),
      trailing: StatusPill(label: r.status.label, color: s.color),
      onTap: () async {
        await context.push(RequestStatusScreen(request: r));
        await onReturn?.call();
      },
    );
  }
}
