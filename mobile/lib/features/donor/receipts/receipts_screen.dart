import 'package:material_ui/material_ui.dart';

import '../../../app/app_state.dart';
import '../../../app/routes.dart';
import '../../../app/theme/colors.dart';
import '../../../core/format/format.dart';
import '../../../core/models/giving.dart';
import '../../../widgets/app_scaffold.dart';
import '../../../widgets/motion.dart';
import '../../../widgets/state_views.dart';
import '../../../widgets/tiles.dart';
import 'receipt_detail_screen.dart';

class ReceiptsScreen extends StatelessWidget {
  const ReceiptsScreen({super.key});

  @override
  Widget build(BuildContext context) {
    return AppScaffold(
      blobs: 1,
      body: Loader<List<Receipt>>(
        load: context.api.listReceipts,
        isEmpty: (l) => l.isEmpty,
        empty: (_, _) => const EmptyState(
          icon: Icons.receipt_long_outlined,
          title: 'No receipts yet',
          message: 'Your gifts will show here.',
        ),
        header: const [PageTitle('Receipts.'), SizedBox(height: 24)],
        builder: (context, list, _) => [
          for (var i = 0; i < list.length; i++) ...[
            FadeUp(
              index: i,
              child: ReceiptTile(receipt: list[i]),
            ),
            const SizedBox(height: 12),
          ],
        ],
      ),
    );
  }
}

class ReceiptTile extends StatelessWidget {
  const ReceiptTile({super.key, required this.receipt});

  final Receipt receipt;

  @override
  Widget build(BuildContext context) {
    final r = receipt;
    return GlassTile(
      icon: r.target.icon,
      title: Fmt.ksh(r.amount),
      subtitle: '${r.target.label} · ${Fmt.date(r.createdAt)}',
      trailing: receiptStatusPill(r.status),
      onTap: () => context.push(ReceiptDetailScreen(receipt: r)),
    );
  }
}

Widget receiptStatusPill(PaymentStatus s) => switch (s) {
  PaymentStatus.paid => const StatusPill(label: 'Paid', icon: Icons.check_rounded),
  PaymentStatus.failed => const StatusPill(label: 'Failed', color: AppColors.danger),
  PaymentStatus.refunded => const StatusPill(label: 'Refunded', icon: Icons.undo_rounded),
  PaymentStatus.pending => const StatusPill(label: 'Pending', color: AppColors.warning),
};
