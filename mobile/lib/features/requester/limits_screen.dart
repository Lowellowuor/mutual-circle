import 'package:material_ui/material_ui.dart';

import '../../app/app_state.dart';
import '../../app/routes.dart';
import '../../core/format/format.dart';
import '../../core/models/category.dart';
import '../../core/models/help_request.dart';
import '../../widgets/app_scaffold.dart';
import '../../widgets/buttons.dart';
import '../../widgets/motion.dart';
import '../../widgets/state_views.dart';
import '../../widgets/tiles.dart';
import 'requester_shell.dart';

/// "Your limits": what can be asked for and how often.
class LimitsScreen extends StatelessWidget {
  const LimitsScreen({super.key, this.afterRegistration = false});

  final bool afterRegistration;

  static String describe(CategoryLimit l) => l.category == HelpCategory.food
      ? '1 bundle · ${l.frequency}'
      : '${Fmt.ksh(l.minAmount)} to ${Fmt.ksh(l.maxAmount)} · ${l.frequency}';

  @override
  Widget build(BuildContext context) {
    return AppScaffold(
      blobs: 1,
      showBack: !afterRegistration,
      bottom: afterRegistration
          ? AppButton(
              label: 'Start',
              icon: Icons.arrow_forward_rounded,
              onTap: () => context.resetTo(const RequesterShell()),
            )
          : null,
      body: Loader<List<CategoryLimit>>(
        load: context.api.getLimits,
        isEmpty: (l) => l.isEmpty,
        header: [
          PageTitle(
            'Your limits.',
            subtitle: afterRegistration
                ? 'You are in. Here is what you can ask for.'
                : 'What you can ask for, and how often.',
          ),
          const SizedBox(height: 24),
        ],
        builder: (context, list, _) => [
          for (var i = 0; i < list.length; i++) ...[
            FadeUp(
              index: i,
              child: GlassTile(
                icon: list[i].category.icon,
                title: list[i].category.label,
                subtitle: describe(list[i]),
                trailing: StatusPill(label: '${list[i].remaining} left'),
              ),
            ),
            const SizedBox(height: 12),
          ],
        ],
      ),
    );
  }
}
