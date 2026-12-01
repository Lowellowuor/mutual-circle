import 'package:material_ui/material_ui.dart';

import '../../../app/app_state.dart';
import '../../../app/routes.dart';
import '../../../core/format/format.dart';
import '../../../core/models/giving.dart';
import '../../../widgets/app_scaffold.dart';
import '../../../widgets/buttons.dart';
import '../../../widgets/motion.dart';
import '../../../widgets/state_views.dart';
import '../../../widgets/tiles.dart';
import 'pledge_create_screen.dart';
import 'pledge_detail_screen.dart';

class PledgesScreen extends StatefulWidget {
  const PledgesScreen({super.key});

  @override
  State<PledgesScreen> createState() => _PledgesScreenState();
}

class _PledgesScreenState extends State<PledgesScreen> {
  final _loader = GlobalKey<LoaderState<List<Pledge>>>();

  Future<void> _create() async {
    final made = await context.push<bool>(const PledgeCreateScreen());
    if (made == true) await _loader.currentState?.reload();
  }

  @override
  Widget build(BuildContext context) {
    return AppScaffold(
      blobs: 2,
      bottom: AppButton(label: 'New pledge', icon: Icons.add_rounded, onTap: _create),
      body: Loader<List<Pledge>>(
        key: _loader,
        load: context.api.listPledges,
        isEmpty: (l) => l.isEmpty,
        empty: (_, _) => const EmptyState(
          icon: Icons.handshake_outlined,
          title: 'No pledges yet',
          message: 'Offer goods or a service, and we match it to a family.',
        ),
        header: const [
          PageTitle('Pledges.', subtitle: 'Goods or services you offer the circle.'),
          SizedBox(height: 24),
        ],
        builder: (context, list, _) => [
          for (var i = 0; i < list.length; i++) ...[
            FadeUp(
              index: i,
              child: GlassTile(
                icon: list[i].type.icon,
                title: list[i].description,
                subtitle: '${list[i].locality} · ${Fmt.date(list[i].createdAt)}',
                trailing: StatusPill(label: list[i].status.label),
                onTap: () => context.push(PledgeDetailScreen(pledge: list[i])),
              ),
            ),
            const SizedBox(height: 12),
          ],
        ],
      ),
    );
  }
}
