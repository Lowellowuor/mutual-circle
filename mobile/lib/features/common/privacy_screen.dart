import 'package:material_ui/material_ui.dart';

import '../../app/theme/app_theme.dart';
import '../../widgets/app_scaffold.dart';
import '../../widgets/glass.dart';
import '../../widgets/motion.dart';

class PrivacyScreen extends StatelessWidget {
  const PrivacyScreen({super.key});

  static const _sections = [
    (
      Icons.face_outlined,
      'Nicknames only',
      'We never ask for your real name. Pick any nickname you like.',
    ),
    (
      Icons.lock_outline_rounded,
      'What we keep',
      'Donors: nickname, phone number and gift history. People asking for help: nickname, phone number, '
          'area, household size and requests. Phone numbers are stored encrypted and only used to send codes, tokens and PINs.',
    ),
    (
      Icons.visibility_off_outlined,
      'What we never share',
      'Donors never see who was helped. People helped never see who gave. '
          'The public ledger shows amounts, categories and times, never names or nicknames. '
          'Donors who choose it show their nickname and gift total on the web leaderboard.',
    ),
    (
      Icons.credit_card_off_outlined,
      'Payments',
      'Paystack handles checkout. The app never sees card or M-Pesa details.',
    ),
    (Icons.block_outlined, 'No tracking', 'No ads, no analytics and no trackers in this app.'),
    (
      Icons.delete_outline_rounded,
      'Your choice',
      'You can delete your account in Settings. If you asked for help, any open request must finish first.',
    ),
    (
      Icons.gavel_outlined,
      'Fair use',
      'Ask only for what you need, within your limits. Requests are checked, and false requests are declined.',
    ),
  ];

  @override
  Widget build(BuildContext context) {
    return AppScaffold(
      blobs: 0,
      body: ListView(
        padding: pagePadding,
        children: [
          const FadeUp(child: PageTitle('Privacy & terms.')),
          const SizedBox(height: 24),
          for (var i = 0; i < _sections.length; i++) ...[
            FadeUp(
              index: i + 1,
              child: GlassCard(
                child: Row(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    IconBubble(_sections[i].$1),
                    const SizedBox(width: 14),
                    Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(_sections[i].$2, style: context.text.titleMedium),
                          const SizedBox(height: 6),
                          Text(_sections[i].$3, style: context.text.bodyMedium),
                        ],
                      ),
                    ),
                  ],
                ),
              ),
            ),
            const SizedBox(height: 12),
          ],
        ],
      ),
    );
  }
}
