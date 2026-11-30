import 'package:material_ui/material_ui.dart';

import '../../../app/app_state.dart';
import '../../../app/routes.dart';
import '../../../app/theme/app_theme.dart';
import '../../../app/theme/colors.dart';
import '../../../core/format/format.dart';
import '../../../core/models/category.dart';
import '../../../core/models/help_request.dart';
import '../../../widgets/app_scaffold.dart';
import '../../../widgets/buttons.dart';
import '../../../widgets/glass.dart';
import '../../../widgets/motion.dart';
import '../../../widgets/stat_card.dart';
import '../../../widgets/state_views.dart';
import '../../../widgets/timeline.dart';
import '../../../widgets/tiles.dart';
import '../pickups/pickup_detail_screen.dart';
import 'declined_screen.dart';
import 'status_style.dart';
import 'token_screen.dart';

/// Request status timeline: Sent -> Checking -> Approved -> Paid / Ready.
class RequestStatusScreen extends StatelessWidget {
  const RequestStatusScreen({super.key, required this.request});

  final HelpRequest request;

  static List<TimelineItem> stepsFor(HelpRequest r) {
    DateTime? at(RequestStatus s) => r.timeline.where((t) => t.status == s).firstOrNull?.at;
    String? when(RequestStatus s) {
      final t = at(s);
      return t == null ? null : Fmt.dateTime(t);
    }

    final last = r.category == HelpCategory.food ? RequestStatus.ready : RequestStatus.paid;
    final declined = r.status == RequestStatus.declined || r.status == RequestStatus.withdrawn;
    final step = r.status.step;
    return [
      TimelineItem(label: 'Sent', done: true, current: step == 0, detail: when(RequestStatus.sent)),
      TimelineItem(
        label: 'Checking',
        done: step >= 1,
        current: step == 1 && !declined,
        detail: when(RequestStatus.checking),
      ),
      if (declined)
        TimelineItem(
          label: r.status == RequestStatus.declined ? 'Declined' : 'Withdrawn',
          done: true,
          failed: true,
          current: true,
          detail: when(r.status),
        )
      else ...[
        TimelineItem(
          label: 'Approved',
          done: step >= 2,
          current: step == 2,
          detail: when(RequestStatus.approved),
        ),
        TimelineItem(
          label: last == RequestStatus.ready ? 'Ready to collect' : 'Paid',
          done: step >= 3,
          current: step == 3,
          detail: when(r.status.isDone || r.status == RequestStatus.ready ? r.status : last),
        ),
      ],
    ];
  }

  @override
  Widget build(BuildContext context) {
    return AppScaffold(
      blobs: 0,
      topTitle: 'Request',
      body: Loader<HelpRequest>(
        load: () => context.api.getRequest(request.id),
        builder: (context, r, _) {
          final style = StatusStyle.of(r.status);
          return [
            FadeUp(
              child: Row(
                children: [
                  IconBubble(
                    r.category.icon,
                    size: 60,
                    color: AppColors.accent,
                    iconColor: AppColors.ink,
                  ),
                  const SizedBox(width: 16),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(r.displayTitle, style: context.text.headlineMedium, maxLines: 2),
                        if (r.amount != null)
                          Text(Fmt.ksh(r.amount!), style: context.text.titleMedium),
                      ],
                    ),
                  ),
                ],
              ),
            ),
            const SizedBox(height: 16),
            FadeUp(
              index: 1,
              child: Row(
                children: [
                  StatusPill(label: r.status.label, icon: style.icon, color: style.color),
                  const SizedBox(width: 10),
                  Expanded(child: Text(style.hint, style: context.text.bodySmall)),
                ],
              ),
            ),
            const SizedBox(height: 20),
            FadeUp(
              index: 2,
              child: GlassCard(child: Timeline(steps: stepsFor(r))),
            ),
            const SizedBox(height: 14),
            FadeUp(
              index: 3,
              child: GlassCard(
                child: Column(
                  children: [
                    InfoRow(label: 'Type', value: r.category.label, icon: r.category.icon),
                    if (r.reference != null)
                      InfoRow(
                        label: switch (r.category) {
                          HelpCategory.food => 'Locker',
                          HelpCategory.power => 'Meter',
                          HelpCategory.school => 'Admission no.',
                          HelpCategory.health => 'Invoice no.',
                        },
                        value: r.category == HelpCategory.power
                            ? Fmt.groups(r.reference!)
                            : r.reference!,
                        icon: Icons.tag_rounded,
                      ),
                    InfoRow(
                      label: 'Sent',
                      value: Fmt.dateTime(r.createdAt),
                      icon: Icons.event_outlined,
                    ),
                  ],
                ),
              ),
            ),
            const SizedBox(height: 20),
            ..._actions(context, r),
          ];
        },
      ),
    );
  }

  List<Widget> _actions(BuildContext context, HelpRequest r) {
    if (r.token != null) {
      return [
        FadeUp(
          index: 4,
          child: AppButton(
            label: 'See my token',
            icon: Icons.bolt_outlined,
            onTap: () => context.push(TokenScreen(request: r)),
          ),
        ),
      ];
    }
    if (r.status == RequestStatus.declined) {
      return [
        FadeUp(
          index: 4,
          child: AppButton(
            label: 'See why',
            icon: Icons.info_outline_rounded,
            onTap: () => context.push(DeclinedScreen(request: r)),
          ),
        ),
      ];
    }
    if (r.status == RequestStatus.ready && r.pickupId != null) {
      return [
        FadeUp(
          index: 4,
          child: AppButton(
            label: 'Go to pickup',
            icon: Icons.lock_open_rounded,
            onTap: () => context.push(PickupDetailScreen(pickupId: r.pickupId!)),
          ),
        ),
      ];
    }
    return const [];
  }
}
