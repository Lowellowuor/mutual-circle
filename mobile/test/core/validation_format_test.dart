import 'package:flutter_test/flutter_test.dart';
import 'package:mutual_circle/core/config.dart';
import 'package:mutual_circle/core/format/format.dart';
import 'package:mutual_circle/core/validation/validators.dart';

void main() {
  group('Validators', () {
    test('Kenyan phone: 9 digits starting 7 or 1', () {
      expect(Validators.kenyanPhone('712345678'), isNull);
      expect(Validators.kenyanPhone('112345678'), isNull);
      expect(Validators.kenyanPhone('712 345 678'), isNull);
      expect(Validators.kenyanPhone('0712345678'), isNull);
      expect(Validators.kenyanPhone('+254712345678'), isNull);
      expect(Validators.kenyanPhone('812345678'), isNotNull);
      expect(Validators.kenyanPhone('71234567'), isNotNull);
      expect(Validators.kenyanPhone(''), isNotNull);
    });

    test('KPLC meter: exactly 11 digits', () {
      expect(Validators.kplcMeter('37123456789'), isNull);
      expect(Validators.kplcMeter('3712 3456 789'), isNull);
      expect(Validators.kplcMeter('3712345678'), isNotNull);
      expect(Validators.kplcMeter('371234567890'), isNotNull);
      expect(Validators.kplcMeter('3712345678a'), isNotNull);
    });

    test('amount within limits', () {
      expect(Validators.amount(500, min: 100, max: 2000), isNull);
      expect(Validators.amount(99, min: 100, max: 2000), isNotNull);
      expect(Validators.amount(2001, min: 100, max: 2000), isNotNull);
      expect(Validators.amount(null, min: 100, max: 2000), isNotNull);
    });

    test('nickname and email', () {
      expect(Validators.nickname('Kijani'), isNull);
      expect(Validators.nickname('K'), isNotNull);
      expect(Validators.nickname('<script>'), isNotNull);
      expect(Validators.email('a@b.co'), isNull);
      expect(Validators.email('nope'), isNotNull);
    });

    test('6-digit code', () {
      expect(Validators.code('123456'), isNull);
      expect(Validators.code('12345'), isNotNull);
    });
  });

  group('Fmt', () {
    test('masks phone numbers', () {
      expect(Fmt.maskPhone('712345678'), '+254 712 ••• 678');
      expect(Fmt.maskPhone('254712345678'), '+254 712 ••• 678');
      expect(Fmt.maskPhone('12'), '+254 ••• •••');
    });

    test('masks email', () => expect(Fmt.maskEmail('kijani@gmail.com'), 'k•••@gmail.com'));

    test('money and numbers', () {
      expect(Fmt.ksh(1000), 'KSh 1,000');
      expect(Fmt.ksh(1234567), 'KSh 1,234,567');
      expect(Fmt.number(0), '0');
      expect(Fmt.compact(12500), '12.5k');
    });

    test('countdown', () {
      expect(Fmt.countdown(const Duration(days: 2, hours: 3)), '2 d 3 h');
      expect(Fmt.countdown(const Duration(minutes: 4, seconds: 5)), '04:05');
      expect(Fmt.countdown(Duration.zero), 'Expired');
    });

    test('groups token digits', () => expect(Fmt.groups('12345678'), '1234 5678'));
  });

  group('AppConfig', () {
    test('accepts https', () {
      expect(
        AppConfig.checkBaseUrl('https://api.example.org', debug: false).host,
        'api.example.org',
      );
    });

    test('rejects http except localhost in debug', () {
      expect(() => AppConfig.checkBaseUrl('http://api.example.org', debug: true), throwsStateError);
      expect(() => AppConfig.checkBaseUrl('http://localhost:8000', debug: false), throwsStateError);
      expect(AppConfig.checkBaseUrl('http://10.0.2.2:8000', debug: true).port, 8000);
      expect(() => AppConfig.checkBaseUrl('', debug: true), throwsStateError);
    });
  });
}
