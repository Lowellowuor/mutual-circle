import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:url_launcher/url_launcher.dart';

/// Opens checkout and sign-in pages. Only https links are ever opened.
abstract final class Browser {
  /// Opens [url] in an in-app browser (Custom Tabs / Safari view).
  static Future<bool> openInApp(Uri url) async {
    if (url.scheme != 'https') return false;
    try {
      if (kIsWeb) {
        return await launchUrl(url, webOnlyWindowName: '_blank');
      }
      return await launchUrl(url, mode: LaunchMode.inAppBrowserView);
    } on Exception {
      return false;
    }
  }

  /// Closes the in-app browser if the platform allows it.
  static Future<void> close() async {
    try {
      if (await supportsCloseForLaunchMode(LaunchMode.inAppBrowserView)) {
        await closeInAppWebView();
      }
    } on Exception {
      // Nothing to close.
    }
  }

  /// Opens a link in the default app (dialler, SMS, WhatsApp web link).
  static Future<bool> openExternal(Uri url) async {
    const allowed = {'https', 'tel', 'sms', 'mailto'};
    if (!allowed.contains(url.scheme)) return false;
    try {
      return await launchUrl(url, mode: LaunchMode.externalApplication);
    } on Exception {
      return false;
    }
  }

  /// Starts a phone call to [number].
  static Future<bool> call(String number) =>
      openExternal(Uri(scheme: 'tel', path: number.replaceAll(RegExp(r'[^\d+]'), '')));
}

