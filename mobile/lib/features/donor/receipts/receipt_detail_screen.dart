import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';

import '../../../app/theme/app_theme.dart';
import '../../../core/format/format.dart';
import '../../../core/models/giving.dart';
import '../../../widgets/app_scaffold.dart';
import '../../../widgets/buttons.dart';
import '../../../widgets/glass.dart';
import '../../../widgets/motion.dart';
import '../../../widgets/stat_card.dart';
import '../../../widgets/toast.dart';
import 'receipts_screen.dart';

class ReceiptDetailScreen extends StatelessWidget {
  const ReceiptDetailScreen({super.key, required this.receipt});

  final Receipt receipt;

  String get _text =>
      'Mutual Circle receipt\n'
      'Reference: ${receipt.reference}\n'
      'Amount: ${Fmt.ksh(receipt.amount)}\n'
      'Date: ${Fmt.dateTime(receipt.createdAt)}\n'
      'Where it went: ${receipt.target.label}';

  @override
  Widget build(BuildContext context) {
    final r = receipt;
    return AppScaffold(
      blobs: 2,
      topTitle: 'Receipt',
      bottom: AppButton.secondary(
        label: 'Copy receipt',
        icon: Icons.copy_rounded,
        onTap: () async {
          await Clipboard.setData(ClipboardData(text: _text));
          if (context.mounted) showToast(context, 'Receipt copied.', kind: ToastKind.success);
        },
      ),
      body: ListView(
        padding: pagePadding,
        children: [
          FadeUp(
            child: Column(
              children: [
                const SizedBox(height: 12),
                IconBubble(r.target.icon, size: 72),
                const SizedBox(height: 16),
                Text(Fmt.ksh(r.amount), style: context.text.displayMedium),
                const SizedBox(height: 8),
                receiptStatusPill(r.status),
              ],
            ),
          ),
          const SizedBox(height: 28),
          FadeUp(
            index: 1,
            child: GlassCard(
              child: Column(
                children: [
                  InfoRow(label: 'Reference', value: r.reference, mono: true),
                  InfoRow(label: 'Date', value: Fmt.dateTime(r.createdAt)),
                  InfoRow(label: 'Where it went', value: r.target.label),
                  InfoRow(label: 'Type', value: r.monthly ? 'Monthly' : 'One gift'),
                  InfoRow(
                    label: 'On the ledger',
                    value: r.anonymous ? 'Anonymous' : 'With your nickname',
                  ),
                  const InfoRow(label: 'Paid with', value: 'Paystack'),
                ],
              ),
            ),
          ),
        ],
      ),
    );
  }
}
