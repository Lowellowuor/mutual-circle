import 'package:material_ui/material_ui.dart';

import '../../../app/routes.dart';
import '../../../app/theme/app_theme.dart';
import '../../../core/models/help_request.dart';
import '../../../widgets/animated_tick.dart';
import '../../../widgets/app_scaffold.dart';
import '../../../widgets/buttons.dart';
import '../requests/request_status_screen.dart';

/// "Sent." with a big tick.
class SentScreen extends StatelessWidget {
  const SentScreen({super.key, required this.request});

  final HelpRequest request;

  @override
  Widget build(BuildContext context) {
    return AppScaffold(
      blobs: 3,
      showBack: false,
      bottom: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          AppButton(label: 'Done', icon: Icons.check_rounded, onTap: () => context.backToRoot()),
          const SizedBox(height: 12),
          AppButton.secondary(
            label: 'See my request',
            icon: Icons.timeline_rounded,
            onTap: () => context.replaceWith(RequestStatusScreen(request: request)),
          ),
        ],
      ),
      body: Center(
        child: Padding(
          padding: const EdgeInsets.symmetric(horizontal: 24),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              const SuccessMark(size: 128),
              const SizedBox(height: 32),
              Semantics(liveRegion: true, child: Text('Sent.', style: context.text.displayLarge)),
              const SizedBox(height: 12),
              Text(
                'We will check it and let you know. Most requests are checked within a day.',
                textAlign: TextAlign.center,
                style: context.text.bodyLarge?.copyWith(color: context.palette.muted),
              ),
            ],
          ),
        ),
      ),
    );
  }
}
