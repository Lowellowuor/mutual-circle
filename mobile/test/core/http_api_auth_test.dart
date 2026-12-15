import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:mutual_circle/app/app_state.dart';
import 'package:mutual_circle/core/api/api.dart';
import 'package:mutual_circle/core/api/http_api.dart';
import 'package:mutual_circle/core/models/account.dart';
import 'package:mutual_circle/core/models/category.dart';
import 'package:mutual_circle/core/storage/prefs.dart';
import 'package:mutual_circle/core/storage/session_store.dart';
import 'package:shared_preferences/shared_preferences.dart';

const _donorSession = 'donor-session-token-0123456789-abcdefghijklmnopqrstuvwxyz';
const _requesterToken = 'requester-session-token-0123456789-abcdefghijklmnopqrstuvwx';

/// Records every request and answers from [routes] ("METHOD /path").
class _Backend {
  _Backend(this.routes);

  final Map<String, http.Response Function(http.Request r)> routes;
  final List<http.Request> calls = [];

  late final client = MockClient((r) async {
    calls.add(r);
    final h = routes['${r.method} ${r.url.path}'];
    return h == null ? http.Response('{"detail":"Not Found"}', 404) : h(r);
  });

  http.Request only(String method, String path) =>
      calls.singleWhere((c) => c.method == method && c.url.path == path);
}

http.Response _json(Object body, [int status = 200, Map<String, String> headers = const {}]) =>
    http.Response(jsonEncode(body), status, headers: {'content-type': 'application/json', ...headers});

HttpApi _api(_Backend b, {void Function()? onUnauthorized}) => HttpApi(
  baseUri: Uri.parse('https://api.example.org'),
  client: b.client,
  onUnauthorized: onUnauthorized,
);

void _expectNoClientHash(http.Request r) {
  expect(r.headers.keys.map((k) => k.toLowerCase()), isNot(contains('x-donor-hash')));
  expect(r.headers.keys.map((k) => k.toLowerCase()), isNot(contains('authorization')));
}

void main() {
  group('donor SMS sign-in', () {
    test('requests a code at POST /donor-auth/otp/request with +254 and no session', () async {
      final b = _Backend({
        'POST /donor-auth/otp/request': (_) => _json({'ok': true, 'expires_in_seconds': 300}),
      });
      final api = _api(b)..useSession(const Session(token: _donorSession, role: Role.donor));
      await api.donorStartPhone(nickname: 'Kijani', phone: '712345678');
      final r = b.only('POST', '/donor-auth/otp/request');
      expect(jsonDecode(r.body), {'phone': '+254712345678'});
      expect(r.headers.containsKey('X-Donor-Session'), isFalse);
      _expectNoClientHash(r);
    });

    test('verifies at POST /donor-auth/otp/verify and returns the donor session', () async {
      final b = _Backend({
        'POST /donor-auth/otp/verify': (_) =>
            _json({'session_token': _donorSession, 'expires_at': '2027-01-13T00:00:00+00:00'}),
      });
      final s = await _api(b).donorVerifyPhone(phone: '712345678', code: '123456');
      expect(s.role, Role.donor);
      expect(s.token, _donorSession);
      expect(jsonDecode(b.only('POST', '/donor-auth/otp/verify').body), {
        'phone': '+254712345678',
        'code': '123456',
      });
    });

    test('a verify reply without a session token is a server error', () async {
      final b = _Backend({'POST /donor-auth/otp/verify': (_) => _json({'ok': true})});
      expect(
        () => _api(b).donorVerifyPhone(phone: '712345678', code: '123456'),
        throwsA(isA<ApiException>().having((e) => e.kind, 'kind', ApiErrorKind.server)),
      );
    });

    test('signed-in donor calls send X-Donor-Session and never a donor hash', () async {
      final b = _Backend({
        'GET /donations/profile': (_) => _json({'display_name': 'Kijani', 'opt_in_ledger': false}),
      });
      final api = _api(b)..useSession(const Session(token: _donorSession, role: Role.donor));
      await api.getDonorProfile();
      final r = b.only('GET', '/donations/profile');
      expect(r.headers['X-Donor-Session'], _donorSession);
      expect(r.headers.containsKey('X-Token'), isFalse);
      _expectNoClientHash(r);
    });

    test('sign out revokes at POST /donor-auth/logout', () async {
      final b = _Backend({'POST /donor-auth/logout': (_) => _json({'ok': true})});
      var expired = 0;
      final api = _api(b, onUnauthorized: () => expired++)
        ..useSession(const Session(token: _donorSession, role: Role.donor));
      await api.signOut();
      expect(b.only('POST', '/donor-auth/logout').headers['X-Donor-Session'], _donorSession);
      expect(expired, 0);
    });

    test('sign out never throws and a 401 there is not a "session ended"', () async {
      final b = _Backend({
        'POST /donor-auth/logout': (_) => _json({'detail': 'Invalid donor session'}, 401),
      });
      var expired = 0;
      final api = _api(b, onUnauthorized: () => expired++)
        ..useSession(const Session(token: _donorSession, role: Role.donor));
      await api.signOut();
      expect(expired, 0);
    });

    test('email and Google are not offered by the real backend yet', () async {
      final api = _api(_Backend({}));
      expect(
        () => api.donorStartEmail(nickname: 'K', email: 'k@example.com'),
        throwsA(isA<ApiException>().having((e) => e.kind, 'kind', ApiErrorKind.notAvailable)),
      );
      expect(
        api.donorGoogleStart,
        throwsA(isA<ApiException>().having((e) => e.kind, 'kind', ApiErrorKind.notAvailable)),
      );
    });
  });

  group('requester SMS sign-in', () {
    test('uses POST /tokens/otp/request and /tokens/otp/verify, then X-Token', () async {
      final b = _Backend({
        'POST /tokens/otp/request': (_) => _json({'ok': true, 'expires_in_seconds': 300}),
        'POST /tokens/otp/verify': (_) => _json({
          'token': '0123456789abcdef',
          'session_token': _requesterToken,
          'expires_at': '2027-01-13T00:00:00+00:00',
        }),
        'GET /requests/mine': (_) => _json({'requests': <Object>[]}),
      });
      final api = _api(b);
      await api.requesterStartPhone(nickname: 'Baraka', phone: '112345678');
      final s = await api.requesterVerifyPhone(phone: '112345678', code: '654321');
      expect(s.role, Role.requester);
      expect(s.token, _requesterToken);
      expect(jsonDecode(b.only('POST', '/tokens/otp/request').body), {'phone': '+254112345678'});
      expect(jsonDecode(b.only('POST', '/tokens/otp/verify').body), {
        'phone': '+254112345678',
        'code': '654321',
      });
      expect(b.calls.where((c) => c.url.path == '/tokens'), isEmpty);

      api.useSession(s);
      await api.listRequests();
      final r = b.only('GET', '/requests/mine');
      expect(r.headers['X-Token'], _requesterToken);
      expect(r.headers.containsKey('X-Donor-Session'), isFalse);
      _expectNoClientHash(r);
    });
  });

  group('friendly code errors', () {
    Future<ApiException> verifyWith(
      String path,
      http.Response res, {
      void Function()? onUnauthorized,
    }) async {
      final b = _Backend({'POST $path': (_) => res});
      final api = _api(b, onUnauthorized: onUnauthorized);
      try {
        if (path.startsWith('/donor')) {
          await api.donorVerifyPhone(phone: '712345678', code: '111111');
        } else {
          await api.requesterVerifyPhone(phone: '712345678', code: '111111');
        }
      } on ApiException catch (e) {
        return e;
      }
      fail('expected an ApiException');
    }

    void expectSafe(ApiException e) {
      expect(e.message, isNot(contains('712345678')));
      expect(e.message, isNot(contains('111111')));
    }

    test('wrong code is "invalid" and does not end any session', () async {
      var expired = 0;
      for (final (path, detail) in [
        ('/donor-auth/otp/verify', 'Incorrect code'),
        ('/tokens/otp/verify', 'Invalid OTP code'),
      ]) {
        final e = await verifyWith(
          path,
          _json({'detail': detail}, 401),
          onUnauthorized: () => expired++,
        );
        expect(e.kind, ApiErrorKind.invalid);
        expect(e.message, contains('not right'));
        expectSafe(e);
      }
      expect(expired, 0);
    });

    test('expired code asks for a new one', () async {
      for (final (path, detail) in [
        ('/donor-auth/otp/verify', 'Code expired. Request a new one'),
        ('/donor-auth/otp/verify', 'Invalid or expired code'),
        ('/tokens/otp/verify', 'OTP code expired; request a new code'),
      ]) {
        final e = await verifyWith(path, _json({'detail': detail}, 401));
        expect(e.kind, ApiErrorKind.codeExpired, reason: detail);
        expect(e.message, contains('expired'));
        expectSafe(e);
      }
    });

    test('lockout after too many wrong tries', () async {
      for (final (path, detail) in [
        ('/donor-auth/otp/verify', 'Too many incorrect attempts. Request a new code'),
        ('/tokens/otp/verify', 'Too many invalid OTP attempts; request a new code'),
      ]) {
        final e = await verifyWith(path, _json({'detail': detail}, 429));
        expect(e.kind, ApiErrorKind.rateLimited);
        expect(e.message, contains('new code'));
        expectSafe(e);
      }
    });

    test('a 429 with Retry-After shows that wait', () async {
      final e = await verifyWith(
        '/donor-auth/otp/verify',
        _json({'detail': 'Too many incorrect attempts. Request a new code'}, 429, {
          'retry-after': '42',
        }),
      );
      expect(e.retryAfter, const Duration(seconds: 42));
    });

    test('resend too soon shows the wait', () async {
      final b = _Backend({
        'POST /donor-auth/otp/request': (_) =>
            _json({'detail': 'Please wait before requesting another code'}, 429),
      });
      try {
        await _api(b).donorStartPhone(nickname: 'K', phone: '712345678');
        fail('expected 429');
      } on ApiException catch (e) {
        expect(e.kind, ApiErrorKind.rateLimited);
        expect(e.retryAfter, const Duration(seconds: 60));
        expect(e.message, contains('60 seconds'));
      }
    });

    test('hourly send limit shows about an hour', () async {
      final b = _Backend({
        'POST /donor-auth/otp/request': (_) =>
            _json({'detail': 'Too many codes requested. Try again in an hour'}, 429),
      });
      try {
        await _api(b).donorStartPhone(nickname: 'K', phone: '712345678');
        fail('expected 429');
      } on ApiException catch (e) {
        expect(e.retryAfter, const Duration(hours: 1));
        expect(e.message, contains('about an hour'));
      }
    });

    test('SMS provider failure is a kind message', () async {
      final b = _Backend({
        'POST /tokens/otp/request': (_) =>
            _json({'detail': 'Failed to deliver verification SMS'}, 502),
      });
      try {
        await _api(b).requesterStartPhone(nickname: 'K', phone: '712345678');
        fail('expected 502');
      } on ApiException catch (e) {
        expect(e.kind, ApiErrorKind.server);
        expect(e.message, contains('could not send the code'));
      }
    });
  });

  group('expired session', () {
    test('a 401 on a signed-in call clears storage and goes back to sign-in', () async {
      SharedPreferences.setMockInitialValues({});
      final b = _Backend({
        'GET /donations/mine': (_) => _json({'detail': 'Donor session expired; sign in again'}, 401),
      });
      late final AppState state;
      final api = _api(b, onUnauthorized: () => state.sessionExpired());
      final store = MemorySessionStore();
      state = AppState(api: api, sessions: store, prefs: await Prefs.load());
      var backToSignIn = 0;
      state.onSessionExpired = () => backToSignIn++;
      // Profile route is missing (404), which sign-in tolerates.
      await state.signIn(const Session(token: _donorSession, role: Role.donor));
      expect(await store.read(), isNotNull);

      await expectLater(
        api.listReceipts(),
        throwsA(isA<ApiException>().having((e) => e.kind, 'kind', ApiErrorKind.unauthorized)),
      );
      await Future<void>.delayed(Duration.zero);
      expect(state.signedIn, isFalse);
      expect(await store.read(), isNull);
      expect(backToSignIn, 1);
    });
  });

  group('money visibility', () {
    test('donor impact reads the total from the signed-in /stats/donated', () async {
      final b = _Backend({
        'GET /stats/impact': (_) =>
            _json({'bundles_delivered': 3, 'utility_meters_paid': 2, 'student_terms_paid': 1}),
        'GET /stats/donated': (_) =>
            _json({'total_donated_pence': 4812300, 'gift_count': 9, 'donor_count': 7}),
        'GET /donors/me/impact': (_) => _json({
          'total_pence': 600000,
          'families_helped': 4,
          'by_category': {'swap_bundle': 100000, 'utility': 500000},
          'badges': {'first_gift': true, 'monthly_giver': false},
        }),
      });
      final api = _api(b)..useSession(const Session(token: _donorSession, role: Role.donor));
      final im = await api.getImpact();
      expect(im.circleTotal, 48123);
      expect(im.circleDonors, 7);
      expect(im.circleFamilies, 6);
      expect(im.myTotal, 6000);
      expect(im.familiesHelped, 4);
      expect(im.byCategory[HelpCategory.power], 5000);
      expect(im.byCategory[HelpCategory.school], 0);
      expect(im.level.name, 'Sprout');
      expect([for (final b in im.badges) b.earned], [true, false, false, false]);
      expect(b.only('GET', '/stats/donated').headers['X-Donor-Session'], _donorSession);
    });

    test('the public ledger page carries no money-in total', () async {
      final b = _Backend({
        'GET /ledger/public': (_) => _json({
          'entry_count': 2,
          'chain_ok': true,
          'last_entries': [
            {
              'id': 'e1',
              'amount_pence': 50000,
              'category': 'utility',
              'created_at': '2026-12-01T10:00:00Z',
              'entry_hash_prefix': 'abcdef012345...',
            },
          ],
        }),
      });
      final page = await _api(b).getLedger();
      expect(page.entryCount, 2);
      expect(page.chainOk, isTrue);
      expect(page.entries.single.amount, 500);
    });
  });
}
