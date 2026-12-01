import 'package:material_ui/material_ui.dart';

import '../../app/app_state.dart';
import '../../app/routes.dart';
import '../../widgets/glass_sheet.dart';
import '../../widgets/toast.dart';
import '../start/role_screen.dart';

Future<void> confirmSignOut(BuildContext context) async {
  final ok = await confirmSheet(
    context,
    title: 'Sign out?',
    message: 'You can sign in again any time with the same details.',
    confirmLabel: 'Sign out',
    icon: Icons.logout_rounded,
  );
  if (!ok || !context.mounted) return;
  await context.app.signOut();
  if (context.mounted) await context.resetTo(const RoleScreen());
}

Future<void> confirmDeleteAccount(BuildContext context) async {
  final ok = await confirmSheet(
    context,
    title: 'Delete account?',
    message:
        'Your nickname, sign-in details and history in this app are removed. '
        'Ledger entries stay, because they never named you.',
    confirmLabel: 'Delete my account',
    icon: Icons.delete_outline_rounded,
    destructive: true,
  );
  if (!ok || !context.mounted) return;
  try {
    await context.app.deleteAccount();
    if (!context.mounted) return;
    showToast(context, 'Your account was deleted.', kind: ToastKind.success);
    await context.resetTo(const RoleScreen());
  } catch (e) {
    if (context.mounted) showError(context, e);
  }
}
