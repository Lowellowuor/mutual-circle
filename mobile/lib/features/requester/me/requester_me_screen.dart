import 'package:material_ui/material_ui.dart';

import '../../../app/app_state.dart';
import '../../../app/routes.dart';
import '../../../core/format/format.dart';
import '../../../widgets/motion.dart';
import '../../../widgets/tab_shell.dart';
import '../../../widgets/tiles.dart';
import '../../common/help_screen.dart';
import '../../common/helplines_screen.dart';
import '../../common/ledger_screen.dart';
import '../../common/me_header.dart';
import '../../common/notifications_screen.dart';
import '../../common/settings_screen.dart';
import '../../common/sign_out.dart';
import '../limits_screen.dart';
import 'change_phone_screen.dart';

class RequesterMeScreen extends StatelessWidget {
  const RequesterMeScreen({super.key});

  @override
  Widget build(BuildContext context) {
    final r = AppScope.of(context).requester;
    final items = <Widget>[
      GlassTile(
        icon: Icons.speed_rounded,
        title: 'Your limits',
        onTap: () => context.push(const LimitsScreen()),
      ),
      GlassTile(
        icon: Icons.phone_iphone_rounded,
        title: 'Change phone',
        onTap: () => context.push(const ChangePhoneScreen()),
      ),
      GlassTile(
        icon: Icons.notifications_none_rounded,
        title: 'Notifications',
        onTap: () => context.push(const NotificationsScreen()),
      ),
      GlassTile(
        icon: Icons.phone_in_talk_outlined,
        title: 'Helplines',
        onTap: () => context.push(const HelplinesScreen()),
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
            nickname: r?.nickname ?? '',
            detail: r == null ? '' : Fmt.maskPhone(r.phoneLocal),
            icon: Icons.phone_iphone_rounded,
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
