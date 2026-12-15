import 'package:material_ui/material_ui.dart';

import '../../../app/app_state.dart';
import '../../../app/theme/app_theme.dart';
import '../../../app/theme/colors.dart';
import '../../../core/format/format.dart';
import '../../../core/models/category.dart';
import '../../../core/models/stats.dart';
import '../../../widgets/app_scaffold.dart';
import '../../../widgets/buttons.dart';
import '../../../widgets/glass.dart';
import '../../../widgets/motion.dart';
import '../../../widgets/stat_card.dart';
import '../../../widgets/state_views.dart';
import '../../../widgets/tab_shell.dart';
import '../../../widgets/tiles.dart';
import '../../../widgets/toast.dart';
import '../../common/share_sheet.dart';

class ImpactScreen extends StatelessWidget {
  const ImpactScreen({super.key});

  @override
  Widget build(BuildContext context) {
    return Loader<Impact>(
      padding: tabPadding(context),
      load: context.api.getImpact,
      header: const [
        FadeUp(child: PageTitle('Your impact.')),
        SizedBox(height: 24),
      ],
      builder: (context, im, _) => [
        FadeUp(child: _TotalCard(impact: im)),
        const FadeUp(index: 1, child: SectionLabel('Where it went')),
        FadeUp(index: 2, child: _CategoryBars(byCategory: im.byCategory)),
        const FadeUp(index: 3, child: SectionLabel('The whole circle')),
        FadeUp(
          index: 4,
          child: Row(
            children: [
              Expanded(
                child: StatCard(
                  icon: Icons.payments_outlined,
                  value: im.circleTotal,
                  label: 'Given',
                  money: true,
                ),
              ),
              const SizedBox(width: 12),
              Expanded(
                child: StatCard(
                  icon: Icons.family_restroom_outlined,
                  value: im.circleFamilies,
                  label: 'Families',
                ),
              ),
            ],
          ),
        ),
        const SizedBox(height: 12),
        FadeUp(
          index: 5,
          child: StatCard(
            icon: Icons.groups_2_outlined,
            value: im.circleDonors,
            label: 'People giving',
          ),
        ),
        const FadeUp(index: 6, child: SectionLabel('Recognition')),
        FadeUp(index: 7, child: _LevelCard(level: im.level)),
        const SizedBox(height: 12),
        FadeUp(index: 8, child: _Badges(badges: im.badges)),
        const SizedBox(height: 12),
        const FadeUp(index: 9, child: _LeaderboardSwitch()),
        const SizedBox(height: 20),
        FadeUp(
          index: 10,
          child: AppButton.secondary(
            label: 'Share my impact',
            icon: Icons.ios_share_rounded,
            onTap: () => showShareSheet(
              context,
              'I have given ${Fmt.ksh(im.myTotal)} through Mutual Circle, helping families in Nairobi. Every shilling is on a public ledger.',
            ),
          ),
        ),
      ],
    );
  }
}

class _TotalCard extends StatelessWidget {
  const _TotalCard({required this.impact});

  final Impact impact;

  @override
  Widget build(BuildContext context) {
    return GlassCard(
      radius: 32,
      padding: const EdgeInsets.all(24),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text('You have given', style: context.text.bodyMedium),
          FittedBox(
            fit: BoxFit.scaleDown,
            alignment: Alignment.centerLeft,
            child: CountUp(
              value: impact.myTotal,
              format: Fmt.ksh,
              style: context.text.displayMedium,
            ),
          ),
          const SizedBox(height: 14),
          Row(
            children: [
              const IconBubble(Icons.family_restroom_outlined, size: 36),
              const SizedBox(width: 10),
              Expanded(
                child: CountUp(
                  value: impact.familiesHelped,
                  format: (v) => '${Fmt.number(v)} families helped',
                  style: context.text.titleMedium,
                ),
              ),
            ],
          ),
        ],
      ),
    );
  }
}

/// Simple horizontal bar chart, one bar per category.
class _CategoryBars extends StatelessWidget {
  const _CategoryBars({required this.byCategory});

  final Map<HelpCategory, int> byCategory;

  @override
  Widget build(BuildContext context) {
    final total = byCategory.values.fold(0, (a, b) => a + b);
    final max = byCategory.values.fold(0, (a, b) => b > a ? b : a);
    return GlassCard(
      child: Column(
        children: [
          for (final c in HelpCategory.values)
            Semantics(
              label: '${c.label}: ${Fmt.ksh(byCategory[c] ?? 0)}',
              excludeSemantics: true,
              child: Padding(
                padding: const EdgeInsets.symmetric(vertical: 8),
                child: Row(
                  children: [
                    IconBubble(c.icon, size: 36),
                    const SizedBox(width: 12),
                    Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Row(
                            children: [
                              Expanded(child: Text(c.label, style: context.text.titleSmall)),
                              Text(Fmt.ksh(byCategory[c] ?? 0), style: context.text.titleSmall),
                            ],
                          ),
                          const SizedBox(height: 6),
                          ProgressBar(value: max == 0 ? 0 : (byCategory[c] ?? 0) / max, height: 8),
                        ],
                      ),
                    ),
                  ],
                ),
              ),
            ),
          if (total == 0)
            Padding(
              padding: const EdgeInsets.only(top: 8),
              child: Text('Your first gift will show here.', style: context.text.bodySmall),
            ),
        ],
      ),
    );
  }
}

class _LevelCard extends StatelessWidget {
  const _LevelCard({required this.level});

  final RecognitionLevel level;

  @override
  Widget build(BuildContext context) {
    return GlassCard(
      child: Row(
        children: [
          Container(
            width: 64,
            height: 64,
            decoration: const BoxDecoration(
              shape: BoxShape.circle,
              gradient: LinearGradient(colors: [AppColors.leaf, AppColors.accent]),
            ),
            child: const Icon(Icons.eco_outlined, color: AppColors.ink, size: 32),
          ),
          const SizedBox(width: 16),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(level.name, style: context.text.headlineSmall),
                const SizedBox(height: 8),
                ProgressBar(value: level.progress),
                const SizedBox(height: 6),
                Text(
                  level.next == null
                      ? 'Top level. Thank you.'
                      : '${Fmt.ksh(level.toNext)} to ${level.next}',
                  style: context.text.bodySmall,
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}

class _Badges extends StatelessWidget {
  const _Badges({required this.badges});

  final List<ImpactBadge> badges;

  @override
  Widget build(BuildContext context) {
    final p = context.palette;
    return GridView.count(
      crossAxisCount: 2,
      shrinkWrap: true,
      physics: const NeverScrollableScrollPhysics(),
      mainAxisSpacing: 12,
      crossAxisSpacing: 12,
      childAspectRatio: 1.15,
      children: [
        for (final b in badges)
          Semantics(
            label: '${b.title}. ${b.description}. ${b.earned ? 'Earned' : 'Not earned yet'}',
            excludeSemantics: true,
            child: Opacity(
              opacity: b.earned ? 1 : 0.5,
              child: GlassCard(
                padding: const EdgeInsets.all(16),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    IconBubble(
                      b.earned ? b.icon : Icons.lock_outline_rounded,
                      size: 40,
                      color: b.earned ? AppColors.accent : null,
                      iconColor: b.earned ? AppColors.ink : p.muted,
                    ),
                    const Spacer(),
                    Text(b.title, style: context.text.titleSmall),
                    Text(
                      b.description,
                      style: context.text.bodySmall,
                      maxLines: 2,
                      overflow: TextOverflow.ellipsis,
                    ),
                  ],
                ),
              ),
            ),
          ),
      ],
    );
  }
}

/// Opts in to the web leaderboard. The public ledger never shows a nickname.
class _LeaderboardSwitch extends StatefulWidget {
  const _LeaderboardSwitch();

  @override
  State<_LeaderboardSwitch> createState() => _LeaderboardSwitchState();
}

class _LeaderboardSwitchState extends State<_LeaderboardSwitch> {
  bool _busy = false;

  Future<void> _set(bool v) async {
    final app = context.app;
    setState(() => _busy = true);
    try {
      app.setDonor(await app.api.setShowOnLedger(v));
      if (mounted) {
        showToast(
          context,
          v
              ? 'Your nickname and total can show on the web leaderboard.'
              : 'You are off the leaderboard.',
          kind: ToastKind.success,
        );
      }
    } catch (e) {
      if (mounted) showError(context, e);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final show = AppScope.of(context).donor?.showOnLedger ?? false;
    return SwitchTile(
      title: 'Join the leaderboard',
      subtitle: 'Nickname and total, web only',
      icon: Icons.verified_outlined,
      value: show,
      onChanged: _busy ? null : _set,
    );
  }
}
