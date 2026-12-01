import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';

import '../../app/theme/app_theme.dart';
import '../../core/browser.dart';
import '../../widgets/glass_sheet.dart';
import '../../widgets/tiles.dart';
import '../../widgets/toast.dart';

/// Share text through WhatsApp, SMS or the clipboard. Nothing personal is
/// ever added to the text.
Future<void> showShareSheet(BuildContext context, String text) {
  return showGlassSheet<void>(
    context,
    builder: (ctx) {
      Future<void> go(Uri uri) async {
        Navigator.of(ctx).pop();
        final ok = await Browser.openExternal(uri);
        if (!ok && context.mounted) showToast(context, 'Could not open that app.');
      }

      return Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Text('Share', style: ctx.text.headlineMedium, textAlign: TextAlign.center),
          const SizedBox(height: 20),
          GlassTile(
            icon: Icons.chat_outlined,
            title: 'WhatsApp',
            onTap: () => go(Uri.https('wa.me', '/', {'text': text})),
          ),
          const SizedBox(height: 10),
          GlassTile(
            icon: Icons.sms_outlined,
            title: 'Text message',
            onTap: () => go(Uri(scheme: 'sms', queryParameters: {'body': text})),
          ),
          const SizedBox(height: 10),
          GlassTile(
            icon: Icons.copy_rounded,
            title: 'Copy',
            onTap: () async {
              await Clipboard.setData(ClipboardData(text: text));
              if (ctx.mounted) Navigator.of(ctx).pop();
              if (context.mounted) showToast(context, 'Copied.', kind: ToastKind.success);
            },
          ),
        ],
      );
    },
  );
}
