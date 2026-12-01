import 'package:material_ui/material_ui.dart';

import '../../../app/app_state.dart';
import '../../../app/routes.dart';
import '../../../app/theme/app_theme.dart';
import '../../../core/format/format.dart';
import '../../../core/models/stats.dart';
import '../../../widgets/app_scaffold.dart';
import '../../../widgets/buttons.dart';
import '../../../widgets/glass.dart';
import '../../../widgets/motion.dart';
import '../../../widgets/skeleton.dart';
import '../../../widgets/stat_card.dart';
import '../../../widgets/state_views.dart';
import '../../../widgets/tab_shell.dart';
import '../../../widgets/tiles.dart';
import '../../common/greeting_header.dart';
import '../../common/ledger_screen.dart';
import '../campaigns/campaigns_screen.dart';
import '../donor_shell.dart';
import '../pledges/pledges_screen.dart';

class DonorHomeScreen extends StatelessWidget {
  const DonorHomeScreen({super.key});

  Future<DonorHome> _load(BuildContext context) async {
    final app = context.app;
    final home = await app.api.getDonorHome();
    refreshUnread(app);
    return home;
  }

  @override
  Widget build(BuildContext context) {
    return Loader<DonorHome>(
      padding: tabPadding(context),
      load: () => _load(context),
      header: const [GreetingHeader(line: 'Thank you for being in the circle.')],
      skeleton: const Column(
        children: [
          SizedBox(height: 24),
          SkeletonCard(lines: 3, leading: false, height: 150),
          SizedBox(height: 14),
          Row(
            children: [
              Expanded(child: SkeletonCard(lines: 2, leading: false, height: 90)),
              SizedBox(width: 14),
              Expanded(child: SkeletonCard(lines: 2, leading: false, height: 90)),
            ],
          ),
        ],
      ),
      builder: (context, h, reload) => [
        const SizedBox(height: 24),
        FadeUp(child: _GivenCard(amount: h.givenThisYear)),
        const SizedBox(height: 14),
        FadeUp(
          index: 1,
          child: Row(
            children: [
              Expanded(
                child: StatCard(
                  icon: Icons.family_restroom_outlined,
                  value: h.familiesHelped,
                  label: 'Families helped',
                ),
              ),
              const SizedBox(width: 14),
              Expanded(
                child: StatCard(
                  icon: Icons.handshake_outlined,
                  value: h.activePledges,
                  label: 'Active pledges',
                  onTap: () => context.push(const PledgesScreen()),
                ),
              ),
            ],
          ),
        ),
        FadeUp(
          index: 2,
          child: SectionLabel(
            'The circle this week',
            trailing: LinkButton(label: 'Ledger', onTap: () => context.push(const LedgerScreen())),
          ),
        ),
        FadeUp(index: 3, child: _WeekCard(week: h.week)),
        const SizedBox(height: 14),
        FadeUp(
          index: 4,
          child: GlassTile(
            icon: Icons.flag_outlined,
            title: 'Campaigns',
            subtitle: 'Give together towards one goal.',
            onTap: () => context.push(const CampaignsScreen()),
          ),
        ),
      ],
    );
  }
}

class _GivenCard extends StatelessWidget {
  const _GivenCard({required this.amount});

  final int amount;

  @override
  Widget build(BuildContext context) {
    return GlassCard(
      radius: 32,
      padding: const EdgeInsets.all(24),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text('Given this year', style: context.text.bodyMedium),
          const SizedBox(height: 6),
          FittedBox(
            fit: BoxFit.scaleDown,
            alignment: Alignment.centerLeft,
            child: CountUp(value: amount, format: Fmt.ksh, style: context.text.displayMedium),
          ),
          const SizedBox(height: 20),
          AppButton(
            label: 'Give now',
            icon: Icons.favorite_outline_rounded,
            height: 56,
            onTap: () => goToTab(context, DonorTab.give),
          ),
        ],
      ),
    );
  }
}

class _WeekCard extends StatelessWidget {
  const _WeekCard({required this.week});

  final CircleWeek week;

  @override
  Widget build(BuildContext context) {
    Widget item(IconData icon, num v, String label, {bool money = false}) => Expanded(
      child: Row(
        children: [
          IconBubble(icon, size: 38),
          const SizedBox(width: 10),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                FittedBox(
                  fit: BoxFit.scaleDown,
                  alignment: Alignment.centerLeft,
                  child: CountUp(
                    value: v,
                    format: (x) => money ? Fmt.ksh(x) : Fmt.number(x),
                    style: context.text.titleMedium,
                  ),
                ),
                Text(
                  label,
                  style: context.text.bodySmall,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                ),
              ],
            ),
          ),
        ],
      ),
    );
    return GlassCard(
      child: Column(
        children: [
          Row(
            children: [
              item(Icons.payments_outlined, week.given, 'Given', money: true),
              const SizedBox(width: 12),
              item(Icons.family_restroom_outlined, week.familiesHelped, 'Families'),
            ],
          ),
          const SizedBox(height: 18),
          Row(
            children: [
              item(Icons.bolt_outlined, week.tokensSent, 'Power tokens'),
              const SizedBox(width: 12),
              item(Icons.shopping_basket_outlined, week.bundlesCollected, 'Bundles'),
            ],
          ),
        ],
      ),
    );
  }
}
