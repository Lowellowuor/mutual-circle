import 'package:material_ui/material_ui.dart';

import 'category.dart';

/// "The circle this week" numbers, public and aggregate.
@immutable
class CircleWeek {
  const CircleWeek({
    required this.given,
    required this.familiesHelped,
    required this.tokensSent,
    required this.bundlesCollected,
  });

  final int given;
  final int familiesHelped;
  final int tokensSent;
  final int bundlesCollected;
}

@immutable
class DonorHome {
  const DonorHome({
    required this.givenThisYear,
    required this.familiesHelped,
    required this.activePledges,
    required this.week,
  });

  final int givenThisYear;
  final int familiesHelped;
  final int activePledges;
  final CircleWeek week;
}

@immutable
class ImpactBadge {
  const ImpactBadge({
    required this.title,
    required this.description,
    required this.icon,
    required this.earned,
  });

  final String title;
  final String description;
  final IconData icon;
  final bool earned;
}

@immutable
class RecognitionLevel {
  const RecognitionLevel({
    required this.name,
    required this.next,
    required this.progress,
    required this.toNext,
  });

  final String name;
  final String? next;

  /// 0..1 progress towards [next].
  final double progress;

  /// KSh still needed for [next].
  final int toNext;
}

@immutable
class Impact {
  const Impact({
    required this.myTotal,
    required this.familiesHelped,
    required this.byCategory,
    required this.circleTotal,
    required this.circleFamilies,
    required this.circleDonors,
    required this.level,
    required this.badges,
  });

  final int myTotal;
  final int familiesHelped;
  final Map<HelpCategory, int> byCategory;
  /// Total donated into the circle. Donor-only: read from the signed-in
  /// `GET /stats/donated`, never from a public route.
  final int circleTotal;
  final int circleFamilies;
  final int circleDonors;
  final RecognitionLevel level;
  final List<ImpactBadge> badges;
}

@immutable
class LedgerEntry {
  const LedgerEntry({
    required this.id,
    required this.amount,
    required this.category,
    required this.createdAt,
    required this.hashPrefix,
    this.nickname,
  });

  final String id;
  final int amount;
  final HelpCategory? category;
  final DateTime createdAt;
  final String hashPrefix;

  /// Only set when a donor chose to show their nickname.
  final String? nickname;
}

@immutable
class LedgerPage {
  const LedgerPage({
    required this.entryCount,
    required this.chainOk,
    required this.entries,
  });

  /// The public ledger carries no money-in total or balance, only entries.
  final int entryCount;
  final bool chainOk;
  final List<LedgerEntry> entries;
}

enum NotificationKind {
  payment(Icons.favorite_outline_rounded),
  request(Icons.receipt_long_outlined),
  pickup(Icons.lock_open_rounded),
  token(Icons.bolt_outlined),
  circle(Icons.groups_2_outlined);

  const NotificationKind(this.icon);
  final IconData icon;
}

@immutable
class AppNotification {
  const AppNotification({
    required this.id,
    required this.title,
    required this.body,
    required this.createdAt,
    required this.kind,
    this.read = false,
  });

  final String id;
  final String title;
  final String body;
  final DateTime createdAt;
  final NotificationKind kind;
  final bool read;
}

@immutable
class Helpline {
  const Helpline({
    required this.name,
    required this.number,
    required this.description,
    this.crisis = false,
  });

  final String name;
  final String number;
  final String description;
  final bool crisis;
}
