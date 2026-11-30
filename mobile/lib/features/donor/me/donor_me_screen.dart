import 'package:material_ui/material_ui.dart';

import '../../../app/app_state.dart';
import '../../../app/routes.dart';
import '../../../core/format/format.dart';
import '../../../widgets/motion.dart';
import '../../../widgets/tab_shell.dart';
import '../../../widgets/tiles.dart';
import '../../common/help_screen.dart';
import '../../common/ledger_screen.dart';
import '../../common/me_header.dart';
import '../../common/notifications_screen.dart';
import '../../common/settings_screen.dart';
import '../../common/sign_out.dart';
import '../campaigns/campaigns_screen.dart';
import '../monthly/monthly_screen.dart';
import '../pledges/pledges_screen.dart';
import '../receipts/receipts_screen.dart';

class DonorMeScreen extends StatelessWidget {
  const DonorMeScreen({super.key});

  @override
  Widget build(BuildContext context) {
    final d = AppScope.of(context).donor;
    final items = <Widget>[
      GlassTile(
        icon: Icons.receipt_long_outlined,
        title: 'Receipts',
        onTap: () => context.push(const ReceiptsScreen()),
      ),
      GlassTile(
        icon: Icons.autorenew_rounded,
        title: 'Monthly giving',
        onTap: () => context.push(const MonthlyScreen()),
      ),
      GlassTile(
        icon: Icons.handshake_outlined,
        title: 'Pledges',
        onTap: () => context.push(const PledgesScreen()),
      ),
      GlassTile(
        icon: Icons.flag_outlined,
        title: 'Campaigns',
        onTap: () => context.push(const CampaignsScreen()),
      ),
      GlassTile(
        icon: Icons.notifications_none_rounded,
        title: 'Notifications',
        onTap: () => context.push(const NotificationsScreen()),
      ),
      GlassTile(
        icon: Icons.verified_outlined,
        title: 'Public ledger',
        onTap: () => context.push(const LedgerScreen()),
      ),
      GlassTile(
        icon: Icons.tune_rounded,
        title: 'Settings',
        onTap: () => context.push(const SettingsScreen()),
      ),
      GlassTile(
        icon: Icons.help_outline_rounded,
        title: 'Help & FAQ',
        onTap: () => context.push(const HelpScreen()),
      ),
      GlassTile(
        icon: Icons.logout_rounded,
        title: 'Sign out',
        chevron: false,
        onTap: () => confirmSignOut(context),
      ),
    ];
    return TabPage(
      children: [
        FadeUp(
          child: MeHeader(
            nickname: d?.nickname ?? '',
            detail: d == null || d.email.isEmpty ? 'Donor' : Fmt.maskEmail(d.email),
            icon: Icons.mail_outline_rounded,
          ),
        ),
        const SizedBox(height: 28),
        for (var i = 0; i < items.length; i++) ...[
          FadeUp(index: i + 1, child: items[i]),
          const SizedBox(height: 10),
        ],
      ],
    );
  }
}
