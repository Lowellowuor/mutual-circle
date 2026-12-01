import 'package:material_ui/material_ui.dart';

import '../../../app/theme/colors.dart';
import '../../../core/models/help_request.dart';

/// Icon, colour and a one-line hint for each request status.
@immutable
class StatusStyle {
  const StatusStyle(this.icon, this.color, this.hint);

  final IconData icon;
  final Color color;
  final String hint;

  static StatusStyle of(RequestStatus s) => switch (s) {
    RequestStatus.sent => const StatusStyle(
      Icons.send_rounded,
      AppColors.fresh,
      'We got it. Checking starts soon.',
    ),
    RequestStatus.checking => const StatusStyle(
      Icons.manage_search_rounded,
      AppColors.warning,
      'Staff are checking it. Usually within a day.',
    ),
    RequestStatus.approved => const StatusStyle(
      Icons.thumb_up_alt_outlined,
      AppColors.vivid,
      'Approved. Payment is on the way.',
    ),
    RequestStatus.paid => const StatusStyle(
      Icons.check_rounded,
      AppColors.vivid,
      'Paid. You are all set.',
    ),
    RequestStatus.ready => const StatusStyle(
      Icons.lock_open_rounded,
      AppColors.vivid,
      'Ready. Collect it from your locker.',
    ),
    RequestStatus.collected => const StatusStyle(
      Icons.check_rounded,
      AppColors.vivid,
      'Collected.',
    ),
    RequestStatus.declined => const StatusStyle(
      Icons.close_rounded,
      AppColors.danger,
      'Not this time. Tap to see why.',
    ),
    RequestStatus.withdrawn => const StatusStyle(
      Icons.undo_rounded,
      AppColors.muted,
      'You withdrew this request.',
    ),
  };
}
