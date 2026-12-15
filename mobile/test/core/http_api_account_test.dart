import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:mutual_circle/core/api/api.dart';
import 'package:mutual_circle/core/api/http_api.dart';
import 'package:mutual_circle/core/format/format.dart';
import 'package:mutual_circle/core/models/account.dart';
import 'package:mutual_circle/core/models/category.dart';
import 'package:mutual_circle/core/models/giving.dart';
import 'package:mutual_circle/core/models/help_request.dart';
import 'package:mutual_circle/core/models/stats.dart';

const _requester = Session(token: 'requester-session', role: Role.requester);
const _donor = Session(token: 'donor-session', role: Role.donor);

const _me = {
  'nickname': 'Baraka',
  'phone_masked': '+254 712 ••• 678',
  'registered': true,
  'area': 'Kibera',
  'household_size': 4,
  'main_need': 'utility',
};

/// Answers one route at a time ("METHOD /path") and keeps every request.
class _Backend {
  _Backend(this.routes);

  final Map<String, http.Response Function(http.Request r)> routes;
  final List<http.Request> calls = [];
  int expired = 0;

  late final client = MockClient((r) async {
    calls.add(r);
    return routes['${r.method} ${r.url.path}']?.call(r) ?? _error(404, 'Not Found');
  });

  HttpApi api(Session s) => HttpApi(
    baseUri: Uri.parse('https://api.example.org'),
    client: client,
    onUnauthorized: () => expired++,
  )..useSession(s);

  List<String> get paths => [for (final c in calls) '${c.method} ${c.url.path}'];
  Object? get lastBody => jsonDecode(calls.last.body);
}

http.Response _json(Object body, [int status = 200]) => http.Response.bytes(
  utf8.encode(jsonEncode(body)),
  status,
  headers: {'content-type': 'application/json'},
);

/// The backend's own error shape.
http.Response _error(int status, String reason, [Map<String, Object> extra = const {}]) =>
    _json({...extra, 'ok': false, 'reason': reason, 'status': status}, status);

Future<ApiException> _failure(Future<Object?> Function() call) async {
  try {
    await call();
  } on ApiException catch (e) {
    return e;
  }
  fail('expected an ApiException');
}

void main() {
  group('signing out and deleting the account', () {
    test('requester sign-out revokes the token on the server', () async {
      final b = _Backend({'POST /tokens/logout': (_) => _json({'ok': true})});
      await b.api(_requester).signOut();
      expect(b.paths, ['POST /tokens/logout']);
      expect(b.calls.single.headers['X-Token'], 'requester-session');
    });

    test('a token that was already revoked still signs out quietly', () async {
      final b = _Backend({'POST /tokens/logout': (_) => _error(401, 'Signed out')});
      await b.api(_requester).signOut();
      expect(b.expired, 0);
    });

    test('each role deletes its own account', () async {
      final b = _Backend({
        'DELETE /me': (_) => _json({'ok': true}),
        'DELETE /donors/me': (_) => _json({'ok': true}),
      });
      await b.api(_requester).deleteAccount();
      await b.api(_donor).deleteAccount();
      expect(b.paths, ['DELETE /me', 'DELETE /donors/me']);
    });

    test('deleting with a request in progress says so', () async {
      final b = _Backend({
        'DELETE /me': (_) => _error(409, 'Cannot erase subject records while in flight'),
      });
      final e = await _failure(b.api(_requester).deleteAccount);
      expect(e.kind, ApiErrorKind.conflict);
      expect(e.message, contains('request in progress'));
    });
  });

  group('requester profile', () {
    test('reads /me and can only ever show the masked number', () async {
      final b = _Backend({'GET /me': (_) => _json(_me)});
      final p = await b.api(_requester).getRequesterProfile();
      expect(p.nickname, 'Baraka');
      expect(p.registered, isTrue);
      expect(p.householdSize, 4);
      expect(p.mainNeed, HelpCategory.power);
      expect(Fmt.maskPhone(p.phoneLocal), '+254 712 ••• 678');
    });

    test('saves the nickname with PATCH /me', () async {
      final b = _Backend({'PATCH /me': (_) => _json(_me)});
      await b.api(_requester).requesterSetNickname('Baraka');
      expect(b.lastBody, {'nickname': 'Baraka'});
    });

    test('sends the registration answers once', () async {
      final b = _Backend({'POST /me/registration': (_) => _json(_me)});
      final p = await b
          .api(_requester)
          .submitRegistration(
            const Registration(
              area: 'Kibera',
              householdSize: 4,
              mainNeed: HelpCategory.power,
              consent: true,
            ),
          );
      expect(b.paths, ['POST /me/registration']);
      expect(b.lastBody, {
        'area': 'Kibera',
        'household_size': 4,
        'main_need': 'utility',
        'consent': true,
      });
      expect(p.registered, isTrue);
    });

    test('the helped total is the one the server added up', () async {
      final b = _Backend({
        'GET /me/helped': (_) => _json({'helped_total_pence': 1234500, 'request_count': 45}),
      });
      expect(await b.api(_requester).getHelpedTotal(), 12345);
      expect(b.paths, ['GET /me/helped']);
    });

    test('limits', () async {
      final b = _Backend({
        'GET /me/limits': (_) => _json({
          'limits': [
            {
              'category': 'utility',
              'min_pence': 100,
              'max_pence': 10000000,
              'frequency': 'each bill once a month',
              'remaining': 3,
            },
          ],
        }),
      });
      final l = (await b.api(_requester).getLimits()).single;
      expect((l.category, l.minAmount, l.maxAmount, l.remaining), (
        HelpCategory.power,
        1,
        100000,
        3,
      ));
    });
  });

  group('changing the phone number', () {
    test('texts a code to the new number, then checks it', () async {
      final b = _Backend({
        'POST /me/phone/start': (_) => _json({'ok': true, 'expires_in_seconds': 300}),
        'POST /me/phone/verify': (_) => _json(_me),
      });
      final api = b.api(_requester);
      await api.requesterChangePhoneStart('712345678');
      expect(b.lastBody, {'phone': '+254712345678'});
      await api.requesterChangePhoneVerify(phone: '712345678', code: '123456');
      expect(b.lastBody, {'phone': '+254712345678', 'code': '123456'});
      expect(b.calls.every((c) => c.headers['X-Token'] == 'requester-session'), isTrue);
    });

    for (final (status, reason, kind) in [
      (400, 'Incorrect code', ApiErrorKind.invalid),
      (400, 'Code expired. Request a new one', ApiErrorKind.codeExpired),
      (429, 'Too many incorrect attempts. Request a new code', ApiErrorKind.rateLimited),
      (409, 'That number already has an account', ApiErrorKind.conflict),
    ]) {
      test('"$reason" keeps the person signed in', () async {
        final b = _Backend({'POST /me/phone/verify': (_) => _error(status, reason)});
        final e = await _failure(
          () => b.api(_requester).requesterChangePhoneVerify(phone: '712345678', code: '111111'),
        );
        expect(e.kind, kind);
        expect(e.message, isNot(contains('712345678')));
        expect(b.expired, 0);
      });
    }

    test('a 401 here means the session ended', () async {
      final b = _Backend({'POST /me/phone/start': (_) => _error(401, 'Signed out')});
      final e = await _failure(() => b.api(_requester).requesterChangePhoneStart('712345678'));
      expect(e.kind, ApiErrorKind.unauthorized);
      expect(b.expired, 1);
    });
  });

  group('requests and pickups', () {
    final swap = {
      'id': 'r1',
      'type': 'swap',
      'category': 'swap_bundle',
      'amount_pence': null,
      'metadata': {'bundle': 'hygiene', 'location': 'Kibera Hub'},
      'status': 'verified',
      'pickup_id': 'r1',
      'timeline': [
        {'status': 'verified', 'at': '2026-12-01T10:00:00Z'},
      ],
      'created_at': '2026-12-01T10:00:00Z',
    };

    test('a verified bundle is ready to collect', () async {
      final b = _Backend({'GET /requests/r1': (_) => _json(swap)});
      final r = await b.api(_requester).getRequest('r1');
      expect(r.status, RequestStatus.ready);
      expect(r.title, 'Hygiene bundle');
      expect(r.reference, 'Kibera Hub');
      expect(r.pickupId, 'r1');
      expect([for (final t in r.timeline) t.status], [RequestStatus.sent, RequestStatus.ready]);
    });

    test('a paid bill has its token and every step with its time', () async {
      final b = _Backend({
        'GET /requests/mine': (_) => _json({
          'requests': [
            {
              'id': 'r2',
              'type': 'pool',
              'category': 'utility',
              'amount_pence': 50000,
              'object_id_display': '37123456789',
              'metadata': <String, Object>{},
              'status': 'fulfilled',
              'kplc_token': '48201937465029184736',
              'timeline': [
                {'status': 'pending_evidence', 'at': '2026-12-01T10:00:00Z'},
                {'status': 'pending_check', 'at': '2026-12-01T11:00:00Z'},
                {'status': 'verified', 'at': '2026-12-01T12:00:00Z'},
                {'status': 'disbursing', 'at': '2026-12-01T13:00:00Z'},
                {'status': 'fulfilled', 'at': '2026-12-01T14:00:00Z'},
              ],
              'created_at': '2026-12-01T10:00:00Z',
            },
            {...swap, 'status': 'rejected', 'decline_reason': 'Photo not clear'},
          ],
        }),
      });
      final list = await b.api(_requester).listRequests();
      final r = list.first;
      expect(r.amount, 500);
      expect(r.token, '48201937465029184736');
      expect(
        [for (final t in r.timeline) (t.status, t.at!.hour)],
        [
          (RequestStatus.sent, 10),
          (RequestStatus.checking, 11),
          (RequestStatus.approved, 12),
          (RequestStatus.paid, 14),
        ],
      );
      expect(list.last.status, RequestStatus.declined);
      expect(list.last.declineReason, 'Photo not clear');
    });

    test('lockers come from the server, and a bundle names its locker', () async {
      const locker = {
        'id': 'kibera-hub',
        'name': 'Kibera Hub',
        'area': 'Kibera',
        'address': 'Kibera Drive',
        'hours': '8am to 6pm',
      };
      final b = _Backend({
        'GET /lockers': (_) => _json({
          'lockers': [locker],
        }),
        'POST /requests/swap': (_) => _json({
          'id': 'r1',
          'type': 'swap',
          'bundle_category': 'food',
          'locker_location': 'Kibera Hub',
          'status': 'verified',
          'created_at': '2026-12-01T10:00:00Z',
        }),
      });
      final api = b.api(_requester);
      final draft = RequestDraft(HelpCategory.food)
        ..bundle = FoodBundle.food
        ..householdSize = 5
        ..locker = (await api.listLockers()).single;
      final r = await api.submitRequest(draft);
      expect(b.lastBody, {
        'bundle_category': 'food',
        'locker_location': 'Kibera Hub',
        'locker_id': 'kibera-hub',
        'household_size': 5,
      });
      expect((r.title, r.reference), ('Food bundle', 'Kibera Hub'));
    });

    test('pickups: PIN and QR while waiting, no PIN once collected', () async {
      Map<String, Object?> pickup(String id, {required bool collected}) => {
        'id': id,
        'request_id': id,
        'locker': {'id': '', 'name': 'Kibera Hub', 'area': '', 'address': '', 'hours': ''},
        'bundle': 'Standard Pantry',
        'pin': collected ? null : '483920',
        'qr_payload': 'MTC-LK-KIB-1',
        'expires_at': '2026-12-08T10:00:00Z',
        'collected': collected,
      };
      final b = _Backend({
        'GET /pickups/mine': (_) => _json({
          'pickups': [pickup('a', collected: false), pickup('b', collected: true)],
        }),
      });
      final [waiting, done] = await b.api(_requester).listPickups();
      expect((waiting.pin, waiting.qrData), ('483920', 'MTC-LK-KIB-1'));
      expect(waiting.bundle, FoodBundle.food);
      expect(done.collected, isTrue);
      expect(done.pin, isNot(contains(RegExp(r'\d'))));
    });

    test('power: each meter keeps its own photo, even after a failed upload', () async {
      final dir = await Directory.systemTemp.createTemp('mc_meter');
      addTearDown(() => dir.delete(recursive: true));
      final photo = File('${dir.path}/meter.jpg')..writeAsBytesSync([0xff, 0xd8, 0xff, 0]);
      var sent = 0;
      var firstUploads = 0;
      final b = _Backend({
        'POST /requests/pool': (_) => _json({
          'id': 'p${++sent}',
          'type': 'pool',
          'category': 'utility',
          'status': 'pending_evidence',
          'created_at': '2026-12-01T10:00:00Z',
        }),
        // The photo arrived, but the reply to the first try was lost.
        'POST /requests/pool/p1/evidence': (_) => ++firstUploads == 1
            ? _error(503, 'Unavailable')
            : _error(409, "Request is in status 'pending_check', not awaiting evidence"),
        'POST /requests/pool/p2/evidence': (_) => _json({'ok': true}),
      });
      final api = b.api(_requester);
      RequestDraft draft(String meter) => RequestDraft(HelpCategory.power)
        ..meter = meter
        ..amount = 500
        ..photoPath = photo.path;
      await _failure(() => api.submitRequest(draft('37123456789')));
      expect((await api.submitRequest(draft('37000000000'))).id, 'p2');
      expect((await api.submitRequest(draft('37123456789'))).id, 'p1');
      expect(b.paths, [
        'POST /requests/pool',
        'POST /requests/pool/p1/evidence',
        'POST /requests/pool',
        'POST /requests/pool/p2/evidence',
        'POST /requests/pool/p1/evidence',
      ]);
    });

    group('sending a bill the backend already has', () {
      final photo = File('${Directory.systemTemp.path}/mc_resume.jpg');
      setUp(() => photo.writeAsBytesSync([0xff, 0xd8, 0xff, 0]));
      tearDown(photo.deleteSync);

      _Backend backend(String status) => _Backend({
        'POST /requests/pool': (_) => _error(429, 'bill_object_cooldown', {
          'message': 'This bill was already sent in the last month.',
        }),
        'GET /requests/mine': (_) => _json({
          'requests': [
            for (final (id, meter) in [('other', '37000000000'), ('mine', '37123456789')])
              {
                'id': id,
                'type': 'pool',
                'category': 'utility',
                'amount_pence': 50000,
                'object_id_display': meter,
                'status': status,
                'created_at': '2026-12-01T10:00:00Z',
              },
          ],
        }),
        'POST /requests/pool/mine/evidence': (_) => _json({'ok': true}),
      });
      RequestDraft draft() => RequestDraft(HelpCategory.power)
        ..meter = '37123456789'
        ..amount = 500
        ..photoPath = photo.path;

      test('sends only the photo if the app closed before it went', () async {
        final b = backend('pending_evidence');
        expect((await b.api(_requester).submitRequest(draft())).id, 'mine');
        expect(b.paths.last, 'POST /requests/pool/mine/evidence');
      });

      test('says so if the photo is already there', () async {
        final b = backend('pending_check');
        final e = await _failure(() => b.api(_requester).submitRequest(draft()));
        expect(e.message, 'This bill was already sent in the last month.');
        expect(b.paths, ['POST /requests/pool', 'GET /requests/mine']);
      });
    });

    test('trying again after the photo failed does not send the bill twice', () async {
      final dir = await Directory.systemTemp.createTemp('mc_photo');
      addTearDown(() => dir.delete(recursive: true));
      final photo = File('${dir.path}/bill.jpg')..writeAsBytesSync([0xff, 0xd8, 0xff, 0]);
      var uploads = 0;
      final b = _Backend({
        'POST /requests/pool': (_) => _json({
          'id': 'r3',
          'type': 'pool',
          'category': 'school_fee',
          'amount_pence': 600000,
          'institution': 'Olympic Primary School',
          'object_id_display': 'ADM-4471',
          // Larger bills go straight to checking; staff still need the photo.
          'status': 'pending_check',
          'created_at': '2026-12-01T10:00:00Z',
        }),
        'POST /requests/pool/r3/evidence': (_) =>
            ++uploads == 1 ? _error(415, 'Invalid file signature.') : _json({'ok': true}),
      });
      final api = b.api(_requester);
      // Going back for another photo makes a new draft of the same bill.
      RequestDraft draft() => RequestDraft(HelpCategory.school)
        ..institution = 'Olympic Primary School'
        ..reference = 'ADM-4471'
        ..amount = 6000
        ..photoPath = photo.path;
      expect(
        (await _failure(() => api.submitRequest(draft()))).message,
        'Use a JPEG or PNG photo.',
      );
      final r = await api.submitRequest(draft());
      expect(r.title, 'Olympic Primary School');
      expect(b.paths, [
        'POST /requests/pool',
        'POST /requests/pool/r3/evidence',
        'POST /requests/pool/r3/evidence',
      ]);
      expect(jsonDecode(b.calls.first.body), {
        'category': 'school_fee',
        'hashed_object_id': 'ADM-4471',
        'amount_pence': 600000,
        'institution': 'Olympic Primary School',
      });
    });

    test('trying again after a lost reply uses the same idempotency key', () async {
      var tries = 0;
      final b = _Backend({
        'POST /requests/swap': (_) =>
            ++tries == 1 ? _error(503, 'Unavailable') : _json({...swap, 'locker_location': 'K'}),
      });
      final api = b.api(_requester);
      final draft = RequestDraft(HelpCategory.food);
      await _failure(() => api.submitRequest(draft));
      await api.submitRequest(draft);
      await api.submitRequest(draft);
      final keys = [for (final c in b.calls) c.headers['Idempotency-Key']];
      expect(keys[0], keys[1]);
      expect(keys[2], isNot(keys[1]), reason: 'a new request after a success');
    });
  });

  group('donor', () {
    test('home figures come from the server', () async {
      final b = _Backend({
        'GET /donors/me/home': (_) =>
            _json({'given_this_year_pence': 250000, 'families_helped': 7, 'active_pledges': 2}),
        'GET /stats/week': (_) => _json({
          'given_pence': 900000,
          'families_helped': 12,
          'tokens_sent': 5,
          'bundles_collected': 6,
        }),
      });
      final h = await b.api(_donor).getDonorHome();
      expect((h.givenThisYear, h.familiesHelped, h.activePledges), (2500, 7, 2));
      expect((h.week.given, h.week.tokensSent), (9000, 5));
      expect(b.calls.every((c) => c.headers['X-Donor-Session'] == 'donor-session'), isTrue);
    });

    test('monthly gift: read, change, pause, cancel, none', () async {
      final plan = {
        'amount_pence': 100000,
        'category': 'swap_bundle',
        'campaign_id': null,
        'next_charge_at': '2027-01-14T09:00:00+00:00',
        'paused': false,
        'automatic': false,
      };
      final b = _Backend({
        'GET /donors/me/monthly': (_) => _json(plan),
        'PATCH /donors/me/monthly': (r) =>
            _json({...plan, ...jsonDecode(r.body) as Map<String, dynamic>}),
        'DELETE /donors/me/monthly': (_) => _json({'ok': true}),
      });
      final api = b.api(_donor);
      final p = (await api.getMonthlyPlan())!;
      expect((p.amount, p.target.category, p.paused), (1000, HelpCategory.food, false));
      expect(p.automatic, isFalse);
      expect((await api.updateMonthlyPlan(amount: 1500)).amount, 1500);
      expect(b.lastBody, {'amount_pence': 150000});
      expect((await api.updateMonthlyPlan(paused: true)).paused, isTrue);
      await api.cancelMonthlyPlan();
      expect(b.paths.last, 'DELETE /donors/me/monthly');

      final none = _Backend({'GET /donors/me/monthly': (_) => _error(404, 'No monthly gift')});
      expect(await none.api(_donor).getMonthlyPlan(), isNull);
    });

    test('a refunded gift stays in receipts, marked as refunded', () async {
      final b = _Backend({
        'GET /donations/mine': (_) => _json({
          'donations': [
            {
              'id': '22222222-bbbb',
              'amount_pence': 50000,
              'status': 'refunded',
              'created_at': '2026-12-01T10:00:00Z',
            },
          ],
        }),
      });
      expect((await b.api(_donor).listReceipts()).single.status, PaymentStatus.refunded);
    });

    test('a payment that failed shows as failed in receipts', () async {
      final b = _Backend({
        'GET /donations/mine': (_) => _json({
          'donations': [
            {
              'id': '11111111-aaaa',
              'reference': 'mc-ref-1',
              'amount_pence': 50000,
              'status': 'payment_failed',
              'campaign_id': 'c1',
              'campaign_title': 'Back to school',
              'created_at': '2026-12-01T10:00:00Z',
            },
          ],
        }),
      });
      final r = (await b.api(_donor).listReceipts()).single;
      expect((r.status, r.reference), (PaymentStatus.failed, 'MC-REF-1'));
      expect(r.target.label, 'Back to school');
    });
  });

  group('notifications', () {
    test('each role reads its own inbox', () async {
      final answer = _json({
        'notifications': [
          {
            'id': 'n1',
            'title': 'Your bundle is ready',
            'content': 'Collect it within 7 days.',
            'kind': 'pickup',
            'created_at': '2026-12-01T10:00:00Z',
            'read_at': null,
          },
        ],
      });
      final b = _Backend({
        'GET /notifications/mine': (_) => answer,
        'GET /donors/me/notifications': (_) => answer,
        'PATCH /notifications/read-all': (_) => _json({'ok': true}),
        'PATCH /donors/me/notifications/read-all': (_) => _json({'ok': true}),
      });
      for (final s in [_requester, _donor]) {
        final api = b.api(s);
        final n = (await api.listNotifications()).single;
        expect((n.title, n.kind, n.read), (
          'Your bundle is ready',
          NotificationKind.pickup,
          false,
        ));
        await api.markAllNotificationsRead();
      }
      expect(b.paths, [
        'GET /notifications/mine',
        'PATCH /notifications/read-all',
        'GET /donors/me/notifications',
        'PATCH /donors/me/notifications/read-all',
      ]);
    });
  });

  group('error text', () {
    Future<String> messageFor(http.Response res) async {
      final b = _Backend({'GET /me/limits': (_) => res});
      return (await _failure(b.api(_requester).getLimits)).message;
    }

    test('shows the message meant for people', () async {
      expect(
        await messageFor(_error(429, 'daily_limit', {'message': 'You can ask again tomorrow.'})),
        'You can ask again tomorrow.',
      );
      expect(await messageFor(_error(409, 'Already collected')), 'Already collected');
    });

    test('hides field errors written for developers', () async {
      final text = await messageFor(
        _error(422, r"String should match pattern '^\d{6}$'", {
          'errors': [<String, Object>{}],
        }),
      );
      expect(text, 'Please check what you entered.');
    });
  });
}
