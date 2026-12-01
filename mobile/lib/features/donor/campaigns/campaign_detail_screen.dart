import 'package:material_ui/material_ui.dart';

import '../../../app/routes.dart';
import '../../../app/theme/app_theme.dart';
import '../../../core/format/format.dart';
import '../../../core/models/category.dart';
import '../../../core/models/giving.dart';
import '../../../widgets/app_scaffold.dart';
import '../../../widgets/buttons.dart';
import '../../../widgets/glass.dart';
import '../../../widgets/motion.dart';
import '../../../widgets/stat_card.dart';
import '../../../widgets/tiles.dart';
import '../give/give_screen.dart';

class CampaignDetailScreen extends StatelessWidget {
  const CampaignDetailScreen({super.key, required this.campaign});

  final Campaign campaign;

  @override
  Widget build(BuildContext context) {
    final c = campaign;
    return AppScaffold(
      blobs: 2,
      bottom: c.closed
          ? null
          : AppButton(
              label: 'Give to this campaign',
              icon: Icons.favorite_outline_rounded,
              onTap: () => context.push(GiveScreen(target: GiveTarget.campaign(c.id, c.title))),
            ),
      body: ListView(
        padding: pagePadding,
        children: [
          FadeUp(child: IconBubble(c.category?.icon ?? Icons.flag_outlined, size: 64)),
          const SizedBox(height: 20),
          FadeUp(
            index: 1,
            child: PageTitle(c.title, size: PageTitleSize.medium, subtitle: c.goalText),
          ),
          const SizedBox(height: 28),
          FadeUp(
            index: 2,
            child: GlassCard(
              radius: 32,
              padding: const EdgeInsets.all(24),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    crossAxisAlignment: CrossAxisAlignment.end,
                    children: [
                      Expanded(
                        child: FittedBox(
                          fit: BoxFit.scaleDown,
                          alignment: Alignment.centerLeft,
                          child: CountUp(
                            value: c.pooled,
                            format: Fmt.ksh,
                            style: context.text.displaySmall,
                          ),
                        ),
                      ),
                      Text('${(c.progress * 100).round()}%', style: context.text.headlineSmall),
                    ],
                  ),
                  Text('raised of ${Fmt.ksh(c.target)}', style: context.text.bodyMedium),
                  const SizedBox(height: 18),
                  ProgressBar(value: c.progress, height: 14),
                ],
              ),
            ),
          ),
          const SizedBox(height: 14),
          FadeUp(
            index: 3,
            child: Row(
              children: [
                Expanded(
                  child: StatCard(
                    icon: Icons.family_restroom_outlined,
                    value: c.coveredCount,
                    label: 'of ${c.targetCount} covered',
                  ),
                ),
                const SizedBox(width: 14),
                Expanded(
                  child: StatCard(
                    icon: Icons.schedule_rounded,
                    value: c.daysRemaining,
                    label: c.closed ? 'Closed' : 'Days left',
                  ),
                ),
              ],
            ),
          ),
          if (c.closed) ...[
            const SizedBox(height: 20),
            const Center(
              child: StatusPill(label: 'Goal reached. Thank you.', icon: Icons.check_rounded),
            ),
          ],
        ],
      ),
    );
  }
}
