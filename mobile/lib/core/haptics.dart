import 'package:flutter/services.dart';

/// Light haptics. Fire-and-forget; failures are ignored.
abstract final class Haptic {
  static void tap() => HapticFeedback.lightImpact().ignore();
  static void select() => HapticFeedback.selectionClick().ignore();
  static void success() => HapticFeedback.mediumImpact().ignore();
  static void error() => HapticFeedback.heavyImpact().ignore();
}
