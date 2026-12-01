/// Input validation. Every function returns null when the value is fine,
/// or a short message to show under the field.
abstract final class Validators {
  static final _nickname = RegExp(r"^[A-Za-z0-9][A-Za-z0-9 _.'-]{1,19}$");
  static final _email = RegExp(r'^[^\s@]+@[^\s@]+\.[A-Za-z]{2,}$');
  static final _phone = RegExp(r'^[71]\d{8}$');
  static final _meter = RegExp(r'^\d{11}$');
  static final _code = RegExp(r'^\d{6}$');
  static final _reference = RegExp(r'^[A-Za-z0-9/-]{3,20}$');

  static String? nickname(String? v) {
    final s = (v ?? '').trim();
    if (s.isEmpty) return 'Pick a nickname.';
    if (s.length < 2) return 'At least 2 characters.';
    if (s.length > 20) return 'Keep it under 20 characters.';
    if (!_nickname.hasMatch(s)) return 'Letters, numbers and spaces only.';
    return null;
  }

  static String? email(String? v) {
    final s = (v ?? '').trim();
    if (s.isEmpty) return 'Enter your email.';
    if (s.length > 254 || !_email.hasMatch(s)) return 'That email does not look right.';
    return null;
  }

  /// Kenyan mobile number without the +254 prefix: 9 digits starting 7 or 1.
  static String? kenyanPhone(String? v) {
    final s = normalisePhone(v ?? '');
    if (s.isEmpty) return 'Enter your phone number.';
    if (!_phone.hasMatch(s)) return 'Use 9 digits starting with 7 or 1.';
    return null;
  }

  /// Strips spaces, a leading 0, or a leading +254 / 254.
  static String normalisePhone(String v) {
    var s = v.replaceAll(RegExp(r'[\s-]'), '');
    if (s.startsWith('+254')) s = s.substring(4);
    if (s.startsWith('254') && s.length == 12) s = s.substring(3);
    if (s.startsWith('0') && s.length == 10) s = s.substring(1);
    return s;
  }

  static String? kplcMeter(String? v) {
    final s = (v ?? '').replaceAll(' ', '');
    if (s.isEmpty) return 'Enter your meter number.';
    if (!_meter.hasMatch(s)) return 'KPLC meter numbers have 11 digits.';
    return null;
  }

  static String? code(String? v) => _code.hasMatch(v ?? '') ? null : 'Enter the 6-digit code.';

  static String? amount(int? v, {required int min, required int max}) {
    if (v == null || v <= 0) return 'Enter an amount.';
    if (v < min) return 'The smallest amount is KSh $min.';
    if (v > max) return 'The most you can ask for is KSh $max.';
    return null;
  }

  static String? requiredText(String? v, {String label = 'This', int max = 80}) {
    final s = (v ?? '').trim();
    if (s.isEmpty) return '$label is required.';
    if (s.length < 2) return '$label is too short.';
    if (s.length > max) return '$label is too long.';
    return null;
  }

  /// Admission or invoice numbers: letters, digits, dashes and slashes.
  static String? reference(String? v, {String label = 'Number'}) {
    final s = (v ?? '').trim();
    if (s.isEmpty) return '$label is required.';
    if (!_reference.hasMatch(s)) return 'Use 3-20 letters, numbers, - or /.';
    return null;
  }
}
