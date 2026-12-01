import 'package:material_ui/material_ui.dart';

import '../../../app/routes.dart';
import '../../../app/theme/app_theme.dart';
import '../../../app/theme/colors.dart';
import '../../../core/models/help_request.dart';
import '../../../widgets/app_scaffold.dart';
import '../../../widgets/buttons.dart';
import '../../../widgets/glass.dart';
import '../../../widgets/motion.dart';
import '../../../widgets/tiles.dart';
import '../../common/helplines_screen.dart';
import '../ask/ask_screens.dart';
import '../limits_screen.dart';

/// Declined: the reason, what to do next, and helplines.
class DeclinedScreen extends StatelessWidget {
  const DeclinedScreen({super.key, required this.request});

  final HelpRequest request;

  @override
  Widget build(BuildContext context) {
    return AppScaffold(
      blobs: 1,
      bottom: AppButton(
        label: 'Ask again',
        icon: Icons.refresh_rounded,
        onTap: () => context.replaceWith(askScreenFor(request.category)),
      ),
      body: ListView(
        padding: pagePadding,
        children: [
          const FadeUp(child: PageTitle('Not this time.', subtitle: 'We are sorry. Here is why.')),
          const SizedBox(height: 24),
          FadeUp(
            index: 1,
            child: GlassCard(
              child: Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  IconBubble(
                    Icons.info_outline_rounded,
                    color: AppColors.danger.withValues(alpha: 0.12),
                    iconColor: AppColors.danger,
                  ),
                  const SizedBox(width: 14),
                  Expanded(
                    child: Text(
                      request.declineReason ?? 'The request could not be checked.',
                      style: context.text.bodyLarge,
                    ),
                  ),
                ],
              ),
            ),
          ),
          const FadeUp(index: 2, child: SectionLabel('What next')),
          FadeUp(
            index: 3,
            child: GlassCard(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  for (final (i, line) in const [
                    'Check your limits for this kind of help.',
                    'Make sure the photo is clear and shows the amount.',
                    'Ask again when you are ready.',
                  ].indexed)
                    Padding(
                      padding: const EdgeInsets.symmetric(vertical: 8),
                      child: Row(
                        children: [
                          CircleAvatar(
                            radius: 13,
                            backgroundColor: AppColors.accent,
                            child: Text(
                              '${i + 1}',
                              style: context.text.labelMedium?.copyWith(color: AppColors.ink),
                            ),
                          ),
                          const SizedBox(width: 12),
                          Expanded(child: Text(line, style: context.text.bodyLarge)),
                        ],
                      ),
                    ),
                ],
              ),
            ),
          ),
          const SizedBox(height: 12),
          FadeUp(
            index: 4,
            child: GlassTile(
              icon: Icons.speed_rounded,
              title: 'Your limits',
              onTap: () => context.push(const LimitsScreen()),
            ),
          ),
          const SizedBox(height: 10),
          FadeUp(
            index: 5,
            child: GlassTile(
              icon: Icons.phone_in_talk_outlined,
              title: 'Helplines',
              subtitle: 'Someone to talk to, free',
              onTap: () => context.push(const HelplinesScreen()),
            ),
          ),
        ],
      ),
    );
  }
}
