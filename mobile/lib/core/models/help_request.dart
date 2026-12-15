import 'package:material_ui/material_ui.dart';

import 'category.dart';

/// Where a request is in its journey. Shown as a timeline:
/// Sent -> Checking -> Approved -> Paid / Ready.
enum RequestStatus {
  sent('Sent'),
  checking('Checking'),
  approved('Approved'),
  paid('Paid'),
  ready('Ready to collect'),
  collected('Collected'),
  declined('Declined'),
  withdrawn('Withdrawn');

  const RequestStatus(this.label);
  final String label;

  bool get isOpen => this == sent || this == checking || this == approved || this == ready;
  bool get isDone => this == paid || this == collected;

  /// Position on the 4-step timeline (0..3).
  int get step => switch (this) {
    sent => 0,
    checking => 1,
    approved => 2,
    paid || ready || collected => 3,
    declined || withdrawn => 1,
  };

  /// Maps backend statuses to the app's simpler journey. A food bundle
  /// ([bundle]) is ready to collect as soon as it is verified.
  static RequestStatus fromApi(String? v, {bool bundle = false}) => switch (v) {
    'verified' when bundle => ready,
    'submitted' || 'pending' || 'pending_evidence' => sent,
    'pending_check' || 'flagged' || 'in_review' => checking,
    'verified' || 'approved' || 'submitted_to_partner' || 'disbursing' => approved,
    'voucher_issued' || 'reserved' || 'ready' || 'dispatched' => ready,
    'fulfilled' || 'paid' => paid,
    'collected' => collected,
    'rejected' || 'declined' => declined,
    'withdrawn' => withdrawn,
    _ => checking,
  };
}

enum FoodBundle {
  food('Food bundle', 'Flour, rice, beans, oil, sugar', Icons.rice_bowl_outlined),
  hygiene('Hygiene bundle', 'Soap, pads, toothpaste, detergent', Icons.soap_outlined);

  const FoodBundle(this.label, this.contents, this.icon);
  final String label;
  final String contents;
  final IconData icon;

  /// Also understands the names the web portal uses, such as "Hygiene Kit".
  static FoodBundle fromApi(String? v) =>
      (v ?? '').toLowerCase().contains('hygiene') ? hygiene : food;
}

@immutable
class Locker {
  const Locker({
    required this.id,
    required this.name,
    required this.area,
    required this.address,
    required this.hours,
  });

  final String id;
  final String name;
  final String area;
  final String address;
  final String hours;
}

/// A request being filled in, before it is sent.
class RequestDraft {
  RequestDraft(this.category);

  final HelpCategory category;
  FoodBundle? bundle;
  int? householdSize;
  Locker? locker;
  String? meter;
  int? amount;
  String? institution;
  String? reference;
  String? photoPath;
}

@immutable
class TimelineStep {
  const TimelineStep({required this.status, this.at});

  final RequestStatus status;
  final DateTime? at;
}

@immutable
class HelpRequest {
  const HelpRequest({
    required this.id,
    required this.category,
    required this.status,
    required this.createdAt,
    required this.timeline,
    this.amount,
    this.title,
    this.reference,
    this.token,
    this.units,
    this.declineReason,
    this.pickupId,
  });

  final String id;
  final HelpCategory category;
  final RequestStatus status;
  final DateTime createdAt;
  final List<TimelineStep> timeline;
  final int? amount;

  /// Short label, e.g. "Food bundle" or "Kenyatta National Hospital".
  final String? title;

  /// What the requester typed: meter, admission or invoice number.
  final String? reference;

  /// KPLC token, once paid.
  final String? token;
  final String? units;
  final String? declineReason;
  final String? pickupId;

  String get displayTitle => title ?? category.label;
}

@immutable
class Pickup {
  const Pickup({
    required this.id,
    required this.requestId,
    required this.locker,
    required this.bundle,
    required this.pin,
    required this.qrData,
    required this.expiresAt,
    this.collected = false,
  });

  final String id;
  final String requestId;
  final Locker locker;
  final FoodBundle bundle;
  final String pin;
  final String qrData;
  final DateTime expiresAt;
  final bool collected;
}

/// What a requester may ask for and how often.
@immutable
class CategoryLimit {
  const CategoryLimit({
    required this.category,
    required this.minAmount,
    required this.maxAmount,
    required this.frequency,
    required this.remaining,
  });

  final HelpCategory category;
  final int minAmount;
  final int maxAmount;

  /// e.g. "Once a week"
  final String frequency;

  /// How many more times this period.
  final int remaining;
}

/// KSh from the paid or fulfilled ones among [ownRequests]. Requests still
/// being sent, checked, approved or waiting for pickup, and declined or
/// withdrawn ones, do not count. The backend applies the same rule over every
/// request the person ever made (`Api.getHelpedTotal`).
int helpedTotal(Iterable<HelpRequest> ownRequests) =>
    ownRequests.where((r) => r.status.isDone).fold(0, (sum, r) => sum + (r.amount ?? 0));
