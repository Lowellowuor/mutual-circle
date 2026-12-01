import 'package:material_ui/material_ui.dart';

import '../../app/app_state.dart';
import '../../app/theme/app_theme.dart';
import '../../app/theme/colors.dart';
import '../../core/browser.dart';
import '../../core/models/stats.dart';
import '../../widgets/app_scaffold.dart';
import '../../widgets/glass.dart';
import '../../widgets/motion.dart';
import '../../widgets/state_views.dart';
import '../../widgets/tiles.dart';
import '../../widgets/toast.dart';

/// Free support lines in Kenya, crisis lines first. Tap to call.
class HelplinesScreen extends StatelessWidget {
  const HelplinesScreen({super.key});

  @override
  Widget build(BuildContext context) {
    return AppScaffold(
      blobs: 2,
      body: Loader<List<Helpline>>(
        load: context.api.listHelplines,
        isEmpty: (l) => l.isEmpty,
        header: const [
          PageTitle('Helplines.', subtitle: 'Free and confidential. Tap to call.'),
          SizedBox(height: 24),
        ],
        builder: (context, list, _) {
          final crisis = list.where((h) => h.crisis).toList();
          final other = list.where((h) => !h.crisis).toList();
          return [
            if (crisis.isNotEmpty) ...[
              FadeUp(
                child: GlassCard(
                  tint: AppColors.accent.withValues(alpha: context.palette.isDark ? 0.14 : 0.22),
                  child: Row(
                    children: [
                      const Icon(Icons.favorite_outline_rounded, size: 28),
                      const SizedBox(width: 12),
                      Expanded(
                        child: Text(
                          'If you are in danger or thinking of hurting yourself, call now. You are not alone.',
                          style: context.text.titleSmall,
                        ),
                      ),
                    ],
                  ),
                ),
              ),
              const SizedBox(height: 14),
              for (var i = 0; i < crisis.length; i++) ...[
                FadeUp(
                  index: i + 1,
                  child: HelplineTile(h: crisis[i]),
                ),
                const SizedBox(height: 10),
              ],
            ],
            if (other.isNotEmpty) const SectionLabel('More support'),
            for (var i = 0; i < other.length; i++) ...[
              FadeUp(
                index: i + crisis.length + 1,
                child: HelplineTile(h: other[i]),
              ),
              const SizedBox(height: 10),
            ],
          ];
        },
      ),
    );
  }
}

class HelplineTile extends StatelessWidget {
  const HelplineTile({super.key, required this.h});

  final Helpline h;

  @override
  Widget build(BuildContext context) {
    return Semantics(
      button: true,
      label: 'Call ${h.name}, ${h.number}. ${h.description}',
      excludeSemantics: true,
      child: GlassTile(
        icon: h.crisis ? Icons.support_agent_outlined : Icons.phone_outlined,
        title: h.name,
        subtitle: '${h.number} · ${h.description}',
        trailing: Container(
          width: 44,
          height: 44,
          decoration: const BoxDecoration(color: AppColors.accent, shape: BoxShape.circle),
          child: const Icon(Icons.call_outlined, color: AppColors.ink),
        ),
        onTap: () async {
          final ok = await Browser.call(h.number);
          if (!ok && context.mounted) {
            showToast(context, 'Could not start the call. Dial ${h.number}.');
          }
        },
      ),
    );
  }
}
