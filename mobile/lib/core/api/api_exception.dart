enum ApiErrorKind {
  offline,
  timeout,
  unauthorized,
  notFound,
  conflict,
  rateLimited,
  invalid,
  server,
  notAvailable,
  unknown,
}

/// The only error type screens need to handle. Messages are safe to show
/// and never include tokens, phone numbers or codes.
class ApiException implements Exception {
  const ApiException(this.kind, [this.detail]);

  final ApiErrorKind kind;
  final String? detail;

  bool get isOffline => kind == ApiErrorKind.offline || kind == ApiErrorKind.timeout;

  String get message => switch (kind) {
    ApiErrorKind.offline => 'No internet. Check your connection.',
    ApiErrorKind.timeout => 'That took too long. Try again.',
    ApiErrorKind.unauthorized => 'Your session ended. Please sign in again.',
    ApiErrorKind.notFound => detail ?? 'We could not find that.',
    ApiErrorKind.conflict => detail ?? 'That has already been done.',
    ApiErrorKind.rateLimited => detail ?? 'You have reached your limit for now.',
    ApiErrorKind.invalid => detail ?? 'Please check what you entered.',
    ApiErrorKind.server => 'Something went wrong on our side. Try again soon.',
    ApiErrorKind.notAvailable => 'This is not available yet.',
    ApiErrorKind.unknown => 'Something went wrong. Try again.',
  };

  @override
  String toString() => 'ApiException(${kind.name})';
}

/// Friendly text for any error thrown by the data layer.
String errorText(Object e) => e is ApiException ? e.message : 'Something went wrong. Try again.';
