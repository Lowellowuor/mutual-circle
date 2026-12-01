import 'package:material_ui/material_ui.dart';

import '../../../app/theme/app_theme.dart';
import '../../../core/format/format.dart';
import '../../../core/models/giving.dart';
import '../../../widgets/app_scaffold.dart';
import '../../../widgets/glass.dart';
import '../../../widgets/motion.dart';
import '../../../widgets/stat_card.dart';
import '../../../widgets/timeline.dart';

class PledgeDetailScreen extends StatelessWidget {
  const PledgeDetailScreen({super.key, required this.pledge});

  final Pledge pledge;

  @override
  Widget build(BuildContext context) {
    final p = pledge;
    return AppScaffold(
      blobs: 3,
      topTitle: 'Pledge',
      body: ListView(
        padding: pagePadding,
        children: [
          FadeUp(
            child: Row(
              children: [
                IconBubble(p.type.icon, size: 56),
                const SizedBox(width: 14),
                Expanded(child: Text(p.type.label, style: context.text.titleLarge)),
              ],
            ),
          ),
          const SizedBox(height: 16),
          FadeUp(index: 1, child: Text(p.description, style: context.text.headlineMedium)),
          const SizedBox(height: 24),
          FadeUp(
            index: 2,
            child: GlassCard(
              child: Timeline(
                steps: [
                  for (final s in PledgeStatus.values)
                    TimelineItem(
                      label: s.label,
                      done: s.index <= p.status.index,
                      current: s == p.status,
                    ),
                ],
              ),
            ),
          ),
          const SizedBox(height: 14),
          FadeUp(
            index: 3,
            child: GlassCard(
              child: Column(
                children: [
                  InfoRow(label: 'Area', value: p.locality, icon: Icons.place_outlined),
                  if (p.maxValue != null)
                    InfoRow(
                      label: 'Value',
                      value: Fmt.ksh(p.maxValue!),
                      icon: Icons.payments_outlined,
                    ),
                  InfoRow(
                    label: 'Created',
                    value: Fmt.date(p.createdAt),
                    icon: Icons.event_outlined,
                  ),
                ],
              ),
            ),
          ),
        ],
      ),
    );
  }
}
