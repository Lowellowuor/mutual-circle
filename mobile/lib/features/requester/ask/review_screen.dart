import 'dart:io';

import 'package:material_ui/material_ui.dart';

import '../../../app/app_state.dart';
import '../../../app/routes.dart';
import '../../../app/theme/app_theme.dart';
import '../../../app/theme/colors.dart';
import '../../../core/format/format.dart';
import '../../../core/models/category.dart';
import '../../../core/models/help_request.dart';
import '../../../widgets/app_scaffold.dart';
import '../../../widgets/buttons.dart';
import '../../../widgets/glass.dart';
import '../../../widgets/motion.dart';
import '../../../widgets/stat_card.dart';
import 'sent_screen.dart';

/// Check everything, then send.
class ReviewScreen extends StatefulWidget {
  const ReviewScreen({super.key, required this.draft});

  final RequestDraft draft;

  @override
  State<ReviewScreen> createState() => _ReviewScreenState();
}

class _ReviewScreenState extends State<ReviewScreen> {
  HelpRequest? _sent;

  Future<bool> _send() async {
    _sent = await context.api.submitRequest(widget.draft);
    return true;
  }

  List<(String, String, IconData)> get _rows {
    final d = widget.draft;
    return switch (d.category) {
      HelpCategory.food => [
        ('Bundle', d.bundle?.label ?? '', d.bundle?.icon ?? Icons.shopping_basket_outlined),
        ('People at home', '${d.householdSize ?? '-'}', Icons.family_restroom_outlined),
        ('Pickup', d.locker?.name ?? '', Icons.lock_outline_rounded),
      ],
      HelpCategory.power => [
        ('Meter', Fmt.groups(d.meter ?? ''), Icons.electric_meter_outlined),
        ('Amount', Fmt.ksh(d.amount ?? 0), Icons.payments_outlined),
      ],
      HelpCategory.school || HelpCategory.health => [
        (
          d.category == HelpCategory.school ? 'School' : 'Hospital',
          d.institution ?? '',
          d.category.icon,
        ),
        (
          d.category == HelpCategory.school ? 'Admission no.' : 'Invoice no.',
          d.reference ?? '',
          Icons.tag_rounded,
        ),
        ('Amount', Fmt.ksh(d.amount ?? 0), Icons.payments_outlined),
      ],
    };
  }

  @override
  Widget build(BuildContext context) {
    final d = widget.draft;
    return AppScaffold(
      blobs: 1,
      bottom: AppButton.confirm(
        label: 'Send request',
        icon: Icons.send_rounded,
        onAsync: _send,
        onDone: () {
          final r = _sent;
          if (r != null) context.replaceWith(SentScreen(request: r));
        },
      ),
      body: ListView(
        padding: pagePadding,
        children: [
          const FadeUp(child: PageTitle('Check it.', subtitle: 'Make sure everything is right.')),
          const SizedBox(height: 24),
          FadeUp(
            index: 1,
            child: GlassCard(
              radius: 32,
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    children: [
                      IconBubble(
                        d.category.icon,
                        size: 52,
                        color: AppColors.accent,
                        iconColor: AppColors.ink,
                      ),
                      const SizedBox(width: 14),
                      Text(d.category.label, style: context.text.headlineSmall),
                    ],
                  ),
                  const SizedBox(height: 12),
                  for (final (label, value, icon) in _rows)
                    InfoRow(label: label, value: value, icon: icon),
                ],
              ),
            ),
          ),
          if (d.photoPath != null) ...[
            const SizedBox(height: 14),
            FadeUp(
              index: 2,
              child: ClipRRect(
                borderRadius: BorderRadius.circular(24),
                child: Image.file(
                  File(d.photoPath!),
                  height: 160,
                  fit: BoxFit.cover,
                  cacheWidth: 800,
                ),
              ),
            ),
          ],
          const SizedBox(height: 16),
          FadeUp(
            index: 3,
            child: Row(
              children: [
                Icon(Icons.lock_outline_rounded, size: 16, color: context.palette.muted),
                const SizedBox(width: 6),
                Expanded(
                  child: Text(
                    'Only staff see these details. The ledger shows amount, category and time, never your name.',
                    style: context.text.bodySmall,
                  ),
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}
