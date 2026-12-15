import 'package:material_ui/material_ui.dart';

import 'category.dart';

enum PaymentStatus { pending, paid, failed, refunded }

/// A Paystack checkout opened by the backend. The app never sees keys.
@immutable
class CheckoutSession {
  const CheckoutSession({
    required this.reference,
    required this.checkoutUrl,
    required this.amount,
    this.isDemo = false,
  });

  final String reference;
  final Uri checkoutUrl;
  final int amount;

  /// Demo checkouts (mock data) are simulated in the app; no money moves.
  final bool isDemo;
}

@immutable
class PaymentResult {
  const PaymentResult({required this.reference, required this.status, required this.amount});

  final String reference;
  final PaymentStatus status;
  final int amount;
}

@immutable
class Receipt {
  const Receipt({
    required this.id,
    required this.reference,
    required this.amount,
    required this.target,
    required this.createdAt,
    required this.status,
    this.anonymous = true,
    this.monthly = false,
  });

  final String id;
  final String reference;
  final int amount;
  final GiveTarget target;
  final DateTime createdAt;
  final PaymentStatus status;
  final bool anonymous;
  final bool monthly;
}

@immutable
class MonthlyPlan {
  const MonthlyPlan({
    required this.amount,
    required this.target,
    required this.nextCharge,
    this.paused = false,
    this.automatic = true,
  });

  final int amount;
  final GiveTarget target;
  final DateTime nextCharge;
  final bool paused;

  /// False for M-Pesa and bank gifts: those cannot be charged again, so the
  /// donor gets a reminder each month instead.
  final bool automatic;

  MonthlyPlan copyWith({int? amount, bool? paused}) => MonthlyPlan(
    amount: amount ?? this.amount,
    target: target,
    nextCharge: nextCharge,
    paused: paused ?? this.paused,
    automatic: automatic,
  );
}

@immutable
class Campaign {
  const Campaign({
    required this.id,
    required this.title,
    required this.goalText,
    required this.category,
    required this.target,
    required this.pooled,
    required this.targetCount,
    required this.coveredCount,
    required this.daysRemaining,
    this.closed = false,
  });

  final String id;
  final String title;
  final String goalText;
  final HelpCategory? category;
  final int target;
  final int pooled;
  final int targetCount;
  final int coveredCount;
  final int daysRemaining;
  final bool closed;

  double get progress => target <= 0 ? 0 : (pooled / target).clamp(0, 1).toDouble();
}

enum PledgeType {
  goods('Goods', Icons.inventory_2_outlined),
  serviceCredit('Service credit', Icons.handshake_outlined);

  const PledgeType(this.label, this.icon);
  final String label;
  final IconData icon;

  String get apiName => this == goods ? 'goods' : 'service_credit';
}

enum PledgeStatus {
  awaitingMatch('Waiting for a match'),
  matched('Matched'),
  settled('Settled');

  const PledgeStatus(this.label);
  final String label;

  static PledgeStatus fromApi(String? v) => switch (v) {
    'matched' => matched,
    'settled' => settled,
    _ => awaitingMatch,
  };
}

@immutable
class Pledge {
  const Pledge({
    required this.id,
    required this.type,
    required this.description,
    required this.locality,
    required this.status,
    required this.createdAt,
    this.maxValue,
  });

  final String id;
  final PledgeType type;
  final String description;
  final String locality;
  final PledgeStatus status;
  final DateTime createdAt;
  final int? maxValue;

  bool get isActive => status != PledgeStatus.settled;
}
