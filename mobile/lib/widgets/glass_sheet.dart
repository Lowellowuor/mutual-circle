import 'package:material_ui/material_ui.dart';

import '../app/theme/colors.dart';
import 'buttons.dart';
import 'glass.dart';

/// Opens a glass bottom sheet.
Future<T?> showGlassSheet<T>(BuildContext context, {required WidgetBuilder builder}) {
  return showModalBottomSheet<T>(
    context: context,
    useRootNavigator: true,
    isScrollControlled: true,
    backgroundColor: Colors.transparent,
    elevation: 0,
    barrierColor: Colors.black.withValues(alpha: 0.28),
    builder: (context) {
      final p = Palette.of(context);
      return Padding(
        padding: EdgeInsets.only(
          left: 8,
          right: 8,
          bottom: 8 + MediaQuery.viewInsetsOf(context).bottom,
        ),
        child: Glass(
          radius: 36,
          tint: p.isDark ? const Color(0xEB0E1C13) : Colors.white.withValues(alpha: 0.86),
          padding: EdgeInsets.fromLTRB(24, 12, 24, 20 + MediaQuery.paddingOf(context).bottom),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              Container(
                width: 40,
                height: 5,
                decoration: BoxDecoration(
                  color: p.muted.withValues(alpha: 0.35),
                  borderRadius: BorderRadius.circular(4),
                ),
              ),
              const SizedBox(height: 20),
              builder(context),
            ],
          ),
        ),
      );
    },
  );
}

/// Yes/no sheet. Returns true when confirmed.
Future<bool> confirmSheet(
  BuildContext context, {
  required String title,
  required String message,
  required String confirmLabel,
  IconData? icon,
  bool destructive = false,
}) async {
  final r = await showGlassSheet<bool>(
    context,
    builder: (context) {
      final t = Theme.of(context).textTheme;
      return Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          if (icon != null) ...[
            Align(
              child: IconBubble(
                icon,
                size: 64,
                color: destructive ? AppColors.danger.withValues(alpha: 0.14) : null,
                iconColor: destructive ? AppColors.danger : null,
              ),
            ),
            const SizedBox(height: 16),
          ],
          Text(title, style: t.headlineMedium, textAlign: TextAlign.center),
          const SizedBox(height: 10),
          Text(message, style: t.bodyMedium, textAlign: TextAlign.center),
          const SizedBox(height: 28),
          AppButton.confirm(label: confirmLabel, onTap: () => Navigator.of(context).pop(true)),
          const SizedBox(height: 10),
          AppButton.secondary(label: 'Cancel', onTap: () => Navigator.of(context).pop(false)),
        ],
      );
    },
  );
  return r ?? false;
}
