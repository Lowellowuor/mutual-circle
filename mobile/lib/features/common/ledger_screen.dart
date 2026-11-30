import 'package:material_ui/material_ui.dart';

import '../../app/app_state.dart';
import '../../app/theme/app_theme.dart';
import '../../app/theme/colors.dart';
import '../../core/format/format.dart';
import '../../core/models/stats.dart';
import '../../widgets/app_scaffold.dart';
import '../../widgets/glass.dart';
import '../../widgets/glass_sheet.dart';
import '../../widgets/motion.dart';
import '../../widgets/state_views.dart';

/// Public, tamper-evident ledger. No sign-in needed.
class LedgerScreen extends StatelessWidget {
  const LedgerScreen({super.key});

  void _explain(BuildContext context) {
    showGlassSheet<void>(
      context,
      builder: (ctx) => Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text('How the ledger works', style: ctx.text.headlineMedium),
          const SizedBox(height: 12),
          Text(
            'Every payment out of the circle is written here: amount, category and time. '
            'No names, phone numbers or meter numbers.\n\n'
            'Each entry carries a fingerprint (hash) of the one before it. '
            'If anyone changed an old entry, the chain would break and the badge would turn red.',
            style: ctx.text.bodyLarge,
          ),
        ],
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    return AppScaffold(
      blobs: 3,
      actions: [
        GlassIconButton(
          icon: Icons.info_outline_rounded,
          semanticLabel: 'How the ledger works',
          onTap: () => _explain(context),
        ),
      ],
      body: Loader<LedgerPage>(
        load: () => context.api.getLedger(),
        header: const [
          PageTitle('Public ledger.', subtitle: 'Every shilling out of the circle.'),
          SizedBox(height: 24),
        ],
        builder: (context, page, _) => [
          FadeUp(child: _Summary(page: page)),
          const SectionLabel('Latest'),
          if (page.entries.isEmpty)
            const EmptyState(icon: Icons.receipt_long_outlined, title: 'No entries yet'),
          for (var i = 0; i < page.entries.length; i++) ...[
            FadeUp(
              index: i,
              child: _Entry(e: page.entries[i]),
            ),
            const SizedBox(height: 10),
          ],
        ],
      ),
    );
  }
}

class _Summary extends StatelessWidget {
  const _Summary({required this.page});

  final LedgerPage page;

  @override
  Widget build(BuildContext context) {
    return GlassCard(
      radius: 32,
      padding: const EdgeInsets.all(24),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          ChainBadge(ok: page.chainOk),
          const SizedBox(height: 16),
          Text('Paid out so far', style: context.text.bodyMedium),
          FittedBox(
            fit: BoxFit.scaleDown,
            alignment: Alignment.centerLeft,
            child: CountUp(
              value: page.totalPooled,
              format: Fmt.ksh,
              style: context.text.displayMedium,
            ),
          ),
          Text('${Fmt.number(page.entryCount)} entries', style: context.text.bodyMedium),
        ],
      ),
    );
  }
}

class ChainBadge extends StatelessWidget {
  const ChainBadge({super.key, required this.ok});

  final bool ok;

  @override
  Widget build(BuildContext context) {
    final c = ok ? AppColors.accent : AppColors.danger;
    return Semantics(
      label: ok ? 'Chain verified' : 'Chain broken',
      excludeSemantics: true,
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 7),
        decoration: BoxDecoration(
          color: c.withValues(alpha: 0.16),
          borderRadius: BorderRadius.circular(20),
          border: Border.all(color: c.withValues(alpha: 0.5)),
        ),
        child: Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            Icon(
              ok ? Icons.verified_outlined : Icons.gpp_bad_outlined,
              size: 18,
              color: context.palette.text,
            ),
            const SizedBox(width: 6),
            Text(ok ? 'Chain verified' : 'Chain broken', style: context.text.titleSmall),
          ],
        ),
      ),
    );
  }
}

class _Entry extends StatelessWidget {
  const _Entry({required this.e});

  final LedgerEntry e;

  @override
  Widget build(BuildContext context) {
    final label = e.category?.label ?? 'Circle';
    return Semantics(
      label: '${Fmt.ksh(e.amount)}, $label, ${Fmt.ago(e.createdAt)}',
      child: GlassCard(
        padding: const EdgeInsets.all(16),
        radius: 26,
        child: Row(
          children: [
            IconBubble(e.category?.icon ?? Icons.all_inclusive_rounded),
            const SizedBox(width: 14),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(Fmt.ksh(e.amount), style: context.text.titleMedium),
                  Text(
                    e.nickname == null ? label : '$label · from ${e.nickname}',
                    style: context.text.bodySmall,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                  ),
                ],
              ),
            ),
            Column(
              crossAxisAlignment: CrossAxisAlignment.end,
              children: [
                Text(Fmt.ago(e.createdAt), style: context.text.labelSmall),
                const SizedBox(height: 4),
                Text(
                  '#${e.hashPrefix.length > 8 ? e.hashPrefix.substring(0, 8) : e.hashPrefix}',
                  style: context.text.labelMedium?.copyWith(
                    fontFeatures: const [FontFeature.tabularFigures()],
                    color: context.palette.muted,
                  ),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}
