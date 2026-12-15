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

  /// Every badge in the order shown, with what this donor has earned.
  static List<ImpactBadge> all({
    required bool firstGift,
    required bool monthlyGiver,
    required bool schoolFriend,
    required bool circleKeeper,
  }) => [
    ImpactBadge(
      title: 'First gift',
      description: 'You joined the circle.',
      icon: Icons.auto_awesome_outlined,
      earned: firstGift,
    ),
    ImpactBadge(
      title: 'Monthly giver',
      description: 'Three months in a row.',
      icon: Icons.autorenew_rounded,
      earned: monthlyGiver,
    ),
    ImpactBadge(
      title: 'School friend',
      description: 'Helped a student stay in class.',
      icon: Icons.school_outlined,
      earned: schoolFriend,
    ),
    ImpactBadge(
      title: 'Circle keeper',
      description: 'KSh 25,000 given in total.',
      icon: Icons.verified_outlined,
      earned: circleKeeper,
    ),
  ];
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

  static const _steps = [(0, 'Seed'), (5000, 'Sprout'), (15000, 'Grove'), (50000, 'Forest')];

  /// The level for a donor who has given [total] KSh.
  factory RecognitionLevel.forTotal(int total) {
    var i = 0;
    while (i + 1 < _steps.length && total >= _steps[i + 1].$1) {
      i++;
    }
    if (i == _steps.length - 1) {
      return RecognitionLevel(name: _steps[i].$2, next: null, progress: 1, toNext: 0);
    }
    final lo = _steps[i].$1;
    final hi = _steps[i + 1].$1;
    return RecognitionLevel(
      name: _steps[i].$2,
      next: _steps[i + 1].$2,
      progress: (total - lo) / (hi - lo),
      toNext: hi - total,
    );
  }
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
  });

  final String id;
  final int amount;
  final HelpCategory? category;
  final DateTime createdAt;
  final String hashPrefix;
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
