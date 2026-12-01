import 'package:material_ui/material_ui.dart';

import '../app/theme/app_theme.dart';
import '../core/format/format.dart';
import 'glass.dart';
import 'motion.dart';

/// Small glass card: icon, counted-up number, label.
class StatCard extends StatelessWidget {
  const StatCard({
    super.key,
    required this.icon,
    required this.value,
    required this.label,
    this.money = false,
    this.onTap,
  });

  final IconData icon;
  final num value;
  final String label;
  final bool money;
  final VoidCallback? onTap;

  @override
  Widget build(BuildContext context) {
    return Semantics(
      label: '$label: ${money ? Fmt.ksh(value) : Fmt.number(value)}',
      excludeSemantics: true,
      child: GlassCard(
        onTap: onTap,
        padding: const EdgeInsets.all(18),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            IconBubble(icon, size: 40),
            const SizedBox(height: 14),
            FittedBox(
              fit: BoxFit.scaleDown,
              alignment: Alignment.centerLeft,
              child: CountUp(
                value: value,
                format: (v) => money ? Fmt.ksh(v) : Fmt.number(v),
                style: context.text.headlineMedium,
              ),
            ),
            const SizedBox(height: 2),
            Text(
              label,
              style: context.text.bodySmall,
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
            ),
          ],
        ),
      ),
    );
  }
}

/// A label / value line inside a card.
class InfoRow extends StatelessWidget {
  const InfoRow({
    super.key,
    required this.label,
    required this.value,
    this.icon,
    this.mono = false,
  });

  final String label;
  final String value;
  final IconData? icon;
  final bool mono;

  @override
  Widget build(BuildContext context) {
    final p = context.palette;
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 10),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          if (icon != null) ...[Icon(icon, size: 20, color: p.muted), const SizedBox(width: 12)],
          Expanded(child: Text(label, style: context.text.bodyMedium)),
          const SizedBox(width: 12),
          Flexible(
            child: Text(
              value,
              textAlign: TextAlign.right,
              style: context.text.titleSmall?.copyWith(
                fontFeatures: mono ? const [FontFeature.tabularFigures()] : null,
                letterSpacing: mono ? 0.5 : null,
              ),
            ),
          ),
        ],
      ),
    );
  }
}
