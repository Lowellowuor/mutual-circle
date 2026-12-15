enum ApiErrorKind {
  offline,
  timeout,
  unauthorized,
  notFound,
  conflict,
  rateLimited,
  invalid,

  /// A one-time sign-in code ran out of time. Ask for a new one.
  codeExpired,
  server,
  notAvailable,
  unknown,
}

/// The only error type screens need to handle. Messages are safe to show
/// and never include tokens, phone numbers or codes.
class ApiException implements Exception {
  const ApiException(this.kind, [this.detail, this.retryAfter]);

  final ApiErrorKind kind;
  final String? detail;

  /// How long to wait before trying again, when the backend says so.
  final Duration? retryAfter;

  bool get isOffline => kind == ApiErrorKind.offline || kind == ApiErrorKind.timeout;

  String get message => switch (kind) {
    ApiErrorKind.offline => 'No internet. Check your connection.',
    ApiErrorKind.timeout => 'That took too long. Try again.',
    ApiErrorKind.unauthorized => 'Your session ended. Please sign in again.',
    ApiErrorKind.notFound => detail ?? 'We could not find that.',
    ApiErrorKind.conflict => detail ?? 'That has already been done.',
    ApiErrorKind.rateLimited => detail ?? 'You have reached your limit for now.',
    ApiErrorKind.invalid => detail ?? 'Please check what you entered.',
    ApiErrorKind.codeExpired => detail ?? 'That code has expired. Ask for a new one.',
    ApiErrorKind.server => detail ?? 'Something went wrong on our side. Try again soon.',
    ApiErrorKind.notAvailable => 'This is not available yet.',
    ApiErrorKind.unknown => 'Something went wrong. Try again.',
  };

  @override
  String toString() => 'ApiException(${kind.name})';
}

/// Friendly text for any error thrown by the data layer.
String errorText(Object e) => e is ApiException ? e.message : 'Something went wrong. Try again.';

/// "45 seconds", "3 minutes", "about an hour", "a few hours".
String waitText(Duration d) {
  final s = d.inSeconds;
  if (s <= 1) return '1 second';
  if (s <= 60) return '$s seconds';
  final m = (s / 60).ceil();
  if (m < 60) return '$m minutes';
  if (m <= 90) return 'about an hour';
  return '${(m / 60).round()} hours';
}
