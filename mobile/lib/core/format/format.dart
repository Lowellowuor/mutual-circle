/// Display formatting helpers. No locale package: KSh and English only.
abstract final class Fmt {
  /// 12500 -> "12,500"
  static String number(num v) {
    final neg = v < 0;
    final s = v.abs().round().toString();
    final b = StringBuffer();
    for (var i = 0; i < s.length; i++) {
      if (i > 0 && (s.length - i) % 3 == 0) b.write(',');
      b.write(s[i]);
    }
    return neg ? '-$b' : b.toString();
  }

  /// 12500 -> "KSh 12,500"
  static String ksh(num v) => 'KSh ${number(v)}';

  /// 12500 -> "12.5k" (for compact stats)
  static String compact(num v) {
    if (v >= 1000000) return '${_trim(v / 1000000)}M';
    if (v >= 1000) return '${_trim(v / 1000)}k';
    return number(v);
  }

  static String _trim(num v) {
    final s = v.toStringAsFixed(1);
    return s.endsWith('.0') ? s.substring(0, s.length - 2) : s;
  }

  /// "712345678" -> "+254 712 ••• 678". Never shows the middle digits.
  static String maskPhone(String local) {
    final d = local.replaceAll(RegExp(r'\D'), '');
    final s = d.length > 9 ? d.substring(d.length - 9) : d;
    if (s.length < 6) return '+254 ••• •••';
    return '+254 ${s.substring(0, 3)} ••• ${s.substring(s.length - 3)}';
  }

  /// "kijani@gmail.com" -> "k•••@gmail.com"
  static String maskEmail(String email) {
    final at = email.indexOf('@');
    if (at < 1) return '•••';
    return '${email[0]}•••${email.substring(at)}';
  }

  static const _months = [
    'Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', //
    'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec',
  ];

  /// "28 Nov 2026"
  static String date(DateTime d) {
    final l = d.toLocal();
    return '${l.day} ${_months[l.month - 1]} ${l.year}';
  }

  /// "28 Nov, 14:05"
  static String dateTime(DateTime d) {
    final l = d.toLocal();
    final hh = l.hour.toString().padLeft(2, '0');
    final mm = l.minute.toString().padLeft(2, '0');
    return '${l.day} ${_months[l.month - 1]}, $hh:$mm';
  }

  /// "Just now", "5 min ago", "3 h ago", "Yesterday", "28 Nov"
  static String ago(DateTime d, {DateTime? now}) {
    final n = now ?? DateTime.now();
    final diff = n.difference(d);
    if (diff.inMinutes < 1) return 'Just now';
    if (diff.inMinutes < 60) return '${diff.inMinutes} min ago';
    if (diff.inHours < 24) return '${diff.inHours} h ago';
    if (diff.inDays == 1) return 'Yesterday';
    if (diff.inDays < 7) return '${diff.inDays} days ago';
    final l = d.toLocal();
    return '${l.day} ${_months[l.month - 1]}';
  }

  /// Countdown text: "2 d 4 h", "3 h 12 min", "12:04"
  static String countdown(Duration d) {
    if (d.isNegative || d == Duration.zero) return 'Expired';
    if (d.inDays >= 1) return '${d.inDays} d ${d.inHours % 24} h';
    if (d.inHours >= 1) return '${d.inHours} h ${d.inMinutes % 60} min';
    final m = d.inMinutes.toString().padLeft(2, '0');
    final s = (d.inSeconds % 60).toString().padLeft(2, '0');
    return '$m:$s';
  }

  /// KPLC token "12345678901234567890" -> "1234 5678 9012 3456 7890"
  static String groups(String v, {int size = 4}) {
    final b = StringBuffer();
    for (var i = 0; i < v.length; i++) {
      if (i > 0 && i % size == 0) b.write(' ');
      b.write(v[i]);
    }
    return b.toString();
  }
}
