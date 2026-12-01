import 'package:material_ui/material_ui.dart';

import '../../../app/app_state.dart';
import '../../../app/routes.dart';
import '../../../app/theme/app_theme.dart';
import '../../../core/format/format.dart';
import '../../../core/models/giving.dart';
import '../../../widgets/app_scaffold.dart';
import '../../../widgets/glass.dart';
import '../../../widgets/motion.dart';
import '../../../widgets/state_views.dart';
import '../../../widgets/tiles.dart';
import 'campaign_detail_screen.dart';

class CampaignsScreen extends StatelessWidget {
  const CampaignsScreen({super.key});

  @override
  Widget build(BuildContext context) {
    return AppScaffold(
      blobs: 1,
      body: Loader<List<Campaign>>(
        load: context.api.listCampaigns,
        isEmpty: (l) => l.isEmpty,
        empty: (_, _) => const EmptyState(
          icon: Icons.flag_outlined,
          title: 'No campaigns right now',
          message: 'Check back soon.',
        ),
        header: const [
          PageTitle('Campaigns.', subtitle: 'Give together towards one goal.'),
          SizedBox(height: 24),
        ],
        builder: (context, list, _) => [
          for (var i = 0; i < list.length; i++) ...[
            FadeUp(
              index: i,
              child: CampaignCard(campaign: list[i]),
            ),
            const SizedBox(height: 14),
          ],
        ],
      ),
    );
  }
}

class CampaignCard extends StatelessWidget {
  const CampaignCard({super.key, required this.campaign});

  final Campaign campaign;

  @override
  Widget build(BuildContext context) {
    final c = campaign;
    return GlassCard(
      onTap: () => context.push(CampaignDetailScreen(campaign: c)),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              IconBubble(c.category?.icon ?? Icons.flag_outlined),
              const Spacer(),
              StatusPill(
                label: c.closed ? 'Goal reached' : '${c.daysRemaining} days left',
                icon: c.closed ? Icons.check_rounded : Icons.schedule_rounded,
              ),
            ],
          ),
          const SizedBox(height: 14),
          Text(c.title, style: context.text.headlineSmall),
          const SizedBox(height: 4),
          Text(c.goalText, style: context.text.bodyMedium),
          const SizedBox(height: 16),
          ProgressBar(value: c.progress),
          const SizedBox(height: 8),
          Row(
            children: [
              Expanded(
                child: Text.rich(
                  TextSpan(
                    children: [
                      TextSpan(text: Fmt.ksh(c.pooled), style: context.text.titleSmall),
                      TextSpan(text: ' of ${Fmt.ksh(c.target)}', style: context.text.bodySmall),
                    ],
                  ),
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                ),
              ),
              const SizedBox(width: 8),
              Text('${(c.progress * 100).round()}%', style: context.text.titleSmall),
            ],
          ),
        ],
      ),
    );
  }
}
