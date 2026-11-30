import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';

import '../../../app/theme/app_theme.dart';
import '../../../core/format/format.dart';
import '../../../core/models/help_request.dart';
import '../../../widgets/app_scaffold.dart';
import '../../../widgets/buttons.dart';
import '../../../widgets/glass.dart';
import '../../../widgets/motion.dart';
import '../../../widgets/stat_card.dart';
import '../../../widgets/toast.dart';

/// "Token received": large KPLC token, meter, amount, Copy.
class TokenScreen extends StatelessWidget {
  const TokenScreen({super.key, required this.request});

  final HelpRequest request;

  @override
  Widget build(BuildContext context) {
    final token = request.token ?? '';
    return AppScaffold(
      blobs: 2,
      bottom: AppButton(
        label: 'Copy token',
        icon: Icons.copy_rounded,
        onTap: () async {
          await Clipboard.setData(ClipboardData(text: token));
          if (context.mounted) showToast(context, 'Token copied.', kind: ToastKind.success);
        },
      ),
      body: ListView(
        padding: pagePadding,
        children: [
          const FadeUp(child: PageTitle('Your token.', subtitle: 'Type it into your meter.')),
          const SizedBox(height: 28),
          FadeUp(
            index: 1,
            child: GlassCard(
              radius: 32,
              padding: const EdgeInsets.symmetric(horizontal: 20, vertical: 32),
              child: Column(
                children: [
                  const IconBubble(Icons.bolt_outlined, size: 56),
                  const SizedBox(height: 20),
                  Semantics(
                    label: 'Token ${token.split('').join(' ')}',
                    excludeSemantics: true,
                    child: FittedBox(
                      fit: BoxFit.scaleDown,
                      child: SelectableText(
                        Fmt.groups(token),
                        textAlign: TextAlign.center,
                        style: context.text.headlineMedium?.copyWith(
                          letterSpacing: 1.5,
                          fontFeatures: const [FontFeature.tabularFigures()],
                        ),
                      ),
                    ),
                  ),
                ],
              ),
            ),
          ),
          const SizedBox(height: 14),
          FadeUp(
            index: 2,
            child: GlassCard(
              child: Column(
                children: [
                  InfoRow(
                    label: 'Meter',
                    value: Fmt.groups(request.reference ?? ''),
                    icon: Icons.electric_meter_outlined,
                    mono: true,
                  ),
                  if (request.amount != null)
                    InfoRow(
                      label: 'Amount',
                      value: Fmt.ksh(request.amount!),
                      icon: Icons.payments_outlined,
                    ),
                  if (request.units != null)
                    InfoRow(
                      label: 'Units',
                      value: request.units!,
                      icon: Icons.electric_bolt_outlined,
                    ),
                ],
              ),
            ),
          ),
          const SizedBox(height: 14),
          FadeUp(
            index: 3,
            child: Text(
              'We also sent this token to your phone by SMS.',
              style: context.text.bodySmall,
              textAlign: TextAlign.center,
            ),
          ),
        ],
      ),
    );
  }
}
