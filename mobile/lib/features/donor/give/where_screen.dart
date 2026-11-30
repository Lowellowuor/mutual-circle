import 'package:material_ui/material_ui.dart';

import '../../../app/app_state.dart';
import '../../../app/routes.dart';
import '../../../core/format/format.dart';
import '../../../core/models/category.dart';
import '../../../core/models/giving.dart';
import '../../../widgets/app_scaffold.dart';
import '../../../widgets/motion.dart';
import '../../../widgets/state_views.dart';
import '../../../widgets/tiles.dart';

/// "Where it goes" picker. Pops with a [GiveTarget].
class WhereScreen extends StatelessWidget {
  const WhereScreen({super.key, required this.current});

  final GiveTarget current;

  Future<void> _campaign(BuildContext context) async {
    final t = await context.push<GiveTarget>(const _CampaignPicker());
    if (t != null && context.mounted) context.back(t);
  }

  @override
  Widget build(BuildContext context) {
    final options = <(GiveTarget, String)>[
      (const GiveTarget.anywhere(), 'Where it is needed most'),
      for (final c in HelpCategory.values) (GiveTarget.category(c), c.blurb),
    ];
    return AppScaffold(
      blobs: 1,
      body: ListView(
        padding: pagePadding,
        children: [
          const FadeUp(child: PageTitle('Where it goes.')),
          const SizedBox(height: 24),
          for (var i = 0; i < options.length; i++) ...[
            FadeUp(
              index: i + 1,
              child: ChoiceCard(
                title: options[i].$1.label,
                subtitle: options[i].$2,
                icon: options[i].$1.icon,
                selected: current == options[i].$1,
                onTap: () => context.back(options[i].$1),
              ),
            ),
            const SizedBox(height: 12),
          ],
          FadeUp(
            index: options.length + 1,
            child: GlassTile(
              title: current.isCampaign ? current.label : 'A campaign',
              subtitle: 'Give towards one shared goal',
              icon: Icons.flag_outlined,
              onTap: () => _campaign(context),
            ),
          ),
        ],
      ),
    );
  }
}

class _CampaignPicker extends StatelessWidget {
  const _CampaignPicker();

  @override
  Widget build(BuildContext context) {
    return AppScaffold(
      blobs: 3,
      body: Loader<List<Campaign>>(
        load: () async => (await context.api.listCampaigns()).where((c) => !c.closed).toList(),
        isEmpty: (l) => l.isEmpty,
        empty: (_, _) => const EmptyState(
          icon: Icons.flag_outlined,
          title: 'No open campaigns',
          message: 'Check back soon.',
        ),
        header: const [PageTitle('Pick a campaign.'), SizedBox(height: 24)],
        builder: (context, list, _) => [
          for (var i = 0; i < list.length; i++) ...[
            FadeUp(
              index: i,
              child: GlassTile(
                icon: list[i].category?.icon ?? Icons.flag_outlined,
                title: list[i].title,
                subtitle: '${Fmt.ksh(list[i].pooled)} of ${Fmt.ksh(list[i].target)}',
                onTap: () => context.back(GiveTarget.campaign(list[i].id, list[i].title)),
              ),
            ),
            const SizedBox(height: 12),
          ],
        ],
      ),
    );
  }
}
