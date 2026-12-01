import 'package:material_ui/material_ui.dart';

import '../../../app/app_state.dart';
import '../../../app/routes.dart';
import '../../../core/models/help_request.dart';
import '../../../widgets/app_scaffold.dart';
import '../../../widgets/motion.dart';
import '../../../widgets/state_views.dart';
import '../../../widgets/tab_shell.dart';
import '../../../widgets/tiles.dart';
import 'countdown_text.dart';
import 'pickup_detail_screen.dart';

class PickupsScreen extends StatelessWidget {
  const PickupsScreen({super.key});

  @override
  Widget build(BuildContext context) {
    return Loader<List<Pickup>>(
      padding: tabPadding(context),
      load: context.api.listPickups,
      isEmpty: (l) => l.isEmpty,
      empty: (_, _) => const EmptyState(
        icon: Icons.lock_open_outlined,
        title: 'Nothing to collect',
        message: 'When a food bundle is ready, its locker and PIN show here.',
      ),
      header: const [
        FadeUp(child: PageTitle('Pickups.')),
        SizedBox(height: 24),
      ],
      builder: (context, list, reload) => [
        for (var i = 0; i < list.length; i++) ...[
          FadeUp(
            index: i,
            child: GlassTile(
              icon: list[i].collected ? Icons.check_rounded : Icons.lock_outline_rounded,
              title: list[i].locker.name,
              subtitle: list[i].bundle.label,
              trailing: list[i].collected
                  ? const StatusPill(label: 'Collected')
                  : CountdownPill(until: list[i].expiresAt),
              onTap: () async {
                await context.push(PickupDetailScreen(pickupId: list[i].id, pickup: list[i]));
                await reload();
              },
            ),
          ),
          const SizedBox(height: 12),
        ],
      ],
    );
  }
}
