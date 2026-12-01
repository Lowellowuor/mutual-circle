import 'package:flutter/foundation.dart';

/// Build-time configuration. Nothing secret lives here.
///
///   flutter run --dart-define=API_BASE_URL=https://api.example.org --dart-define=USE_MOCK=false
abstract final class AppConfig {
  /// Base URL of the Mutual Circle backend.
  static const apiBaseUrl = String.fromEnvironment('API_BASE_URL');

  /// When true (default), the app runs on built-in sample data.
  static const useMock = bool.fromEnvironment('USE_MOCK', defaultValue: true);

  static const requestTimeout = Duration(seconds: 20);

  /// Returns the parsed base URL, or throws if it breaks the HTTPS rule.
  /// Plain http is accepted only for a local backend in debug builds.
  static Uri baseUri() => checkBaseUrl(apiBaseUrl, debug: kDebugMode);

  @visibleForTesting
  static Uri checkBaseUrl(String raw, {required bool debug}) {
    final uri = Uri.tryParse(raw.trim());
    if (raw.trim().isEmpty || uri == null || !uri.hasScheme || uri.host.isEmpty) {
      throw StateError('API_BASE_URL is missing or invalid.');
    }
    if (uri.scheme == 'https') return uri;
    const localHosts = {'localhost', '127.0.0.1', '10.0.2.2'};
    if (uri.scheme == 'http' && debug && localHosts.contains(uri.host)) return uri;
    throw StateError('API_BASE_URL must use https.');
  }
}
