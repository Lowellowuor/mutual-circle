import 'package:material_ui/material_ui.dart';

import '../../app/routes.dart';
import '../../app/theme/app_theme.dart';
import '../../app/theme/colors.dart';
import '../../widgets/app_scaffold.dart';
import '../../widgets/buttons.dart';
import '../../widgets/glass.dart';
import '../../widgets/logo.dart';
import '../../widgets/motion.dart';
import '../auth/donor_join_screen.dart';
import '../auth/requester_sign_in_screen.dart';
import '../common/ledger_screen.dart';

/// "Who are you today?"
class RoleScreen extends StatelessWidget {
  const RoleScreen({super.key});

  @override
  Widget build(BuildContext context) {
    return AppScaffold(
      showBack: false,
      blobs: 1,
      body: ListView(
        padding: pagePadding,
        children: [
          const SizedBox(height: 16),
          const FadeUp(
            child: Align(alignment: Alignment.centerLeft, child: CircleLogo(size: 56)),
          ),
          const SizedBox(height: 28),
          const FadeUp(index: 1, child: PageTitle('Who are you today?', size: PageTitleSize.huge)),
          const SizedBox(height: 32),
          FadeUp(
            index: 2,
            child: _RoleCard(
              icon: Icons.volunteer_activism_outlined,
              title: 'I want to give',
              subtitle: 'Give into the circle. Stay anonymous.',
              highlight: true,
              onTap: () => context.push(const DonorJoinScreen()),
            ),
          ),
          const SizedBox(height: 16),
          FadeUp(
            index: 3,
            child: _RoleCard(
              icon: Icons.front_hand_outlined,
              title: 'I need help',
              subtitle: 'Food, power, school or health.',
              onTap: () => context.push(const RequesterSignInScreen()),
            ),
          ),
          const SizedBox(height: 24),
          FadeUp(
            index: 4,
            child: Center(
              child: LinkButton(
                label: 'See the public ledger',
                icon: Icons.verified_outlined,
                onTap: () => context.push(const LedgerScreen()),
              ),
            ),
          ),
        ],
      ),
    );
  }
}

class _RoleCard extends StatelessWidget {
  const _RoleCard({
    required this.icon,
    required this.title,
    required this.subtitle,
    required this.onTap,
    this.highlight = false,
  });

  final IconData icon;
  final String title;
  final String subtitle;
  final VoidCallback onTap;
  final bool highlight;

  @override
  Widget build(BuildContext context) {
    return Semantics(
      button: true,
      label: '$title. $subtitle',
      excludeSemantics: true,
      child: GlassCard(
        onTap: onTap,
        radius: 32,
        padding: const EdgeInsets.all(24),
        child: ConstrainedBox(
          constraints: const BoxConstraints(minHeight: 150),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            mainAxisSize: MainAxisSize.min,
            children: [
              Row(
                children: [
                  IconBubble(
                    icon,
                    size: 56,
                    color: highlight ? AppColors.accent : null,
                    iconColor: highlight ? AppColors.ink : null,
                  ),
                  const Spacer(),
                  Icon(Icons.arrow_forward_rounded, color: context.palette.muted),
                ],
              ),
              const SizedBox(height: 28),
              Text(title, style: context.text.headlineMedium),
              const SizedBox(height: 4),
              Text(subtitle, style: context.text.bodyMedium),
            ],
          ),
        ),
      ),
    );
  }
}
