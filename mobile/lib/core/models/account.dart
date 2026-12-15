import 'package:material_ui/material_ui.dart';

import 'category.dart';

enum Role { donor, requester }

/// A signed-in session. The token is only ever kept in secure storage.
@immutable
class Session {
  const Session({required this.token, required this.role});

  final String token;
  final Role role;
}

@immutable
class DonorProfile {
  const DonorProfile({
    required this.nickname,
    required this.email,
    this.showOnLedger = false,
    this.memberSince,
  });

  final String nickname;
  final String email;
  final bool showOnLedger;
  final DateTime? memberSince;

  DonorProfile copyWith({String? nickname, bool? showOnLedger}) => DonorProfile(
    nickname: nickname ?? this.nickname,
    email: email,
    showOnLedger: showOnLedger ?? this.showOnLedger,
    memberSince: memberSince,
  );
}

@immutable
class RequesterProfile {
  const RequesterProfile({
    required this.nickname,
    required this.phoneLocal,
    this.registered = false,
    this.area,
    this.householdSize,
    this.mainNeed,
  });

  final String nickname;

  /// 9 local digits, or only the first and last three when they come from the
  /// backend, which never sends the full number. Always shown masked.
  final String phoneLocal;
  final bool registered;
  final String? area;
  final int? householdSize;
  final HelpCategory? mainNeed;

  RequesterProfile copyWith({
    String? nickname,
    String? phoneLocal,
    bool? registered,
    String? area,
    int? householdSize,
    HelpCategory? mainNeed,
  }) => RequesterProfile(
    nickname: nickname ?? this.nickname,
    phoneLocal: phoneLocal ?? this.phoneLocal,
    registered: registered ?? this.registered,
    area: area ?? this.area,
    householdSize: householdSize ?? this.householdSize,
    mainNeed: mainNeed ?? this.mainNeed,
  );
}

/// Answers from the short "I need help" registration.
@immutable
class Registration {
  const Registration({
    required this.area,
    required this.householdSize,
    required this.mainNeed,
    required this.consent,
  });

  final String area;
  final int householdSize;
  final HelpCategory mainNeed;
  final bool consent;
}

/// Result of starting Google sign-in: open [url], then poll with [state].
@immutable
class GoogleSignInStart {
  const GoogleSignInStart({required this.url, required this.state, this.isDemo = false});

  final Uri url;
  final String state;
  final bool isDemo;
}

/// Result of finishing Google sign-in.
@immutable
class GoogleSignInResult {
  const GoogleSignInResult({required this.session, required this.needsNickname});

  final Session session;
  final bool needsNickname;
}
