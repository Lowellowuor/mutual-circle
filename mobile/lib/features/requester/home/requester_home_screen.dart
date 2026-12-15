import 'package:material_ui/material_ui.dart';

import '../../../app/app_state.dart';
import '../../../app/routes.dart';
import '../../../app/theme/app_theme.dart';
import '../../../app/theme/colors.dart';
import '../../../core/format/format.dart';
import '../../../core/models/category.dart';
import '../../../core/models/help_request.dart';
import '../../../widgets/app_scaffold.dart';
import '../../../widgets/glass.dart';
import '../../../widgets/motion.dart';
import '../../../widgets/skeleton.dart';
import '../../../widgets/state_views.dart';
import '../../../widgets/tab_shell.dart';
import '../../../widgets/tiles.dart';
import '../../common/greeting_header.dart';
import '../../common/helplines_screen.dart';
import '../ask/ask_screens.dart';
import '../limits_screen.dart';
import '../requests/request_status_screen.dart';
import '../requests/status_style.dart';

/// Home for people asking for help. Every figure here comes from the
/// person's own requests; nothing circle- or platform-wide is shown.
class RequesterHomeScreen extends StatelessWidget {
  const RequesterHomeScreen({super.key});

  Future<({List<HelpRequest> list, int helped})> _load(BuildContext context) async {
    final app = context.app;
    final list = await app.api.listRequests();
    final helped = await app.api.getHelpedTotal();
    refreshUnread(app);
    return (list: list, helped: helped);
  }

  @override
  Widget build(BuildContext context) {
    return Loader<({List<HelpRequest> list, int helped})>(
      padding: tabPadding(context),
      load: () => _load(context),
      header: const [
        GreetingHeader(line: 'What do you need today?'),
        SizedBox(height: 24),
      ],
      skeleton: const SkeletonList(count: 2, header: true),
      builder: (context, data, reload) {
        final (:list, :helped) = data;
        final current = list.where((r) => r.status.isOpen).firstOrNull ?? list.firstOrNull;
        return [
          FadeUp(
            child: _CurrentCard(request: current, onReturn: reload),
          ),
          if (helped > 0) ...[
            const SizedBox(height: 14),
            FadeUp(index: 1, child: HelpedCard(total: helped)),
          ],
          const FadeUp(index: 1, child: SectionLabel('Ask for help')),
          FadeUp(index: 2, child: _AskGrid(onReturn: reload)),
          const SizedBox(height: 14),
          FadeUp(
            index: 3,
            child: GlassTile(
              icon: Icons.speed_rounded,
              title: 'Your limits',
              subtitle: 'What you can ask for, and how often',
              onTap: () => context.push(const LimitsScreen()),
            ),
          ),
          const SizedBox(height: 10),
          FadeUp(
            index: 4,
            child: GlassTile(
              icon: Icons.phone_in_talk_outlined,
              title: 'Helplines',
              subtitle: 'Someone to talk to, free',
              onTap: () => context.push(const HelplinesScreen()),
            ),
          ),
        ];
      },
    );
  }
}

class _CurrentCard extends StatelessWidget {
  const _CurrentCard({required this.request, required this.onReturn});

  final HelpRequest? request;
  final Future<void> Function() onReturn;

  @override
  Widget build(BuildContext context) {
    final r = request;
    if (r == null) {
      return GlassCard(
        radius: 32,
        padding: const EdgeInsets.all(24),
        child: Row(
          children: [
            const IconBubble(Icons.inbox_outlined, size: 52),
            const SizedBox(width: 16),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text('No requests yet', style: context.text.titleLarge),
                  Text('Pick what you need below.', style: context.text.bodyMedium),
                ],
              ),
            ),
          ],
        ),
      );
    }
    final style = StatusStyle.of(r.status);
    return GlassCard(
      radius: 32,
      padding: const EdgeInsets.all(24),
      onTap: () async {
        await context.push(RequestStatusScreen(request: r));
        await onReturn();
      },
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Expanded(child: Text('Your request', style: context.text.bodyMedium)),
              const SizedBox(width: 8),
              StatusPill(label: r.status.label, icon: style.icon, color: style.color),
            ],
          ),
          const SizedBox(height: 12),
          Row(
            children: [
              IconBubble(
                r.category.icon,
                size: 52,
                color: AppColors.accent,
                iconColor: AppColors.ink,
              ),
              const SizedBox(width: 14),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      r.displayTitle,
                      style: context.text.headlineSmall,
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                    ),
                    Text(
                      r.amount == null
                          ? Fmt.ago(r.createdAt)
                          : '${Fmt.ksh(r.amount!)} · ${Fmt.ago(r.createdAt)}',
                      style: context.text.bodyMedium,
                    ),
                  ],
                ),
              ),
            ],
          ),
          const SizedBox(height: 18),
          _MiniSteps(step: r.status.step, declined: r.status == RequestStatus.declined),
          const SizedBox(height: 8),
          Text(style.hint, style: context.text.bodySmall),
        ],
      ),
    );
  }
}

class _MiniSteps extends StatelessWidget {
  const _MiniSteps({required this.step, required this.declined});

  final int step;
  final bool declined;

  @override
  Widget build(BuildContext context) {
    final p = context.palette;
    return Row(
      children: [
        for (var i = 0; i < 4; i++) ...[
          if (i > 0) const SizedBox(width: 6),
          Expanded(
            child: TweenAnimationBuilder<double>(
              tween: Tween(begin: 0, end: i <= step ? 1 : 0),
              duration: Duration(milliseconds: 400 + i * 150),
              curve: Curves.easeOutCubic,
              builder: (_, v, _) => Container(
                height: 6,
                decoration: BoxDecoration(
                  borderRadius: BorderRadius.circular(6),
                  color: Color.lerp(
                    p.muted.withValues(alpha: 0.2),
                    declined && i == step ? AppColors.danger : AppColors.accent,
                    v,
                  ),
                ),
              ),
            ),
          ),
        ],
      ],
    );
  }
}

class _AskGrid extends StatelessWidget {
  const _AskGrid({required this.onReturn});

  final Future<void> Function() onReturn;

  @override
  Widget build(BuildContext context) {
    return GridView.count(
      crossAxisCount: 2,
      shrinkWrap: true,
      physics: const NeverScrollableScrollPhysics(),
      mainAxisSpacing: 14,
      crossAxisSpacing: 14,
      childAspectRatio: 1.05,
      children: [
        for (final c in HelpCategory.values)
          Semantics(
            button: true,
            label: 'Ask for ${c.label}. ${c.blurb}',
            excludeSemantics: true,
            child: GlassCard(
              radius: 30,
              padding: const EdgeInsets.all(18),
              onTap: () async {
                await context.push(askScreenFor(c));
                await onReturn();
              },
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  IconBubble(c.icon, size: 52),
                  const Spacer(),
                  Text(c.label, style: context.text.headlineSmall),
                  Text(
                    c.blurb,
                    style: context.text.bodySmall,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                  ),
                ],
              ),
            ),
          ),
      ],
    );
  }
}

/// "You've been helped with KSh X": the sum of all the person's own requests
/// that were paid or fulfilled, added up by the backend. Counts up when it appears.
class HelpedCard extends StatelessWidget {
  const HelpedCard({super.key, required this.total});

  /// KSh, from `Api.getHelpedTotal`.
  final int total;

  @override
  Widget build(BuildContext context) {
    return Semantics(
      label: "You've been helped with ${Fmt.ksh(total)}",
      excludeSemantics: true,
      child: GlassCard(
        key: const ValueKey('helped-card'),
        radius: 32,
        padding: const EdgeInsets.all(24),
        child: Row(
          children: [
            const IconBubble(
              Icons.volunteer_activism_outlined,
              size: 52,
              color: AppColors.accent,
              iconColor: AppColors.ink,
            ),
            const SizedBox(width: 16),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text("You've been helped with", style: context.text.bodyMedium),
                  FittedBox(
                    fit: BoxFit.scaleDown,
                    alignment: Alignment.centerLeft,
                    child: CountUp(
                      value: total,
                      format: Fmt.ksh,
                      style: context.text.headlineMedium,
                    ),
                  ),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }
}
