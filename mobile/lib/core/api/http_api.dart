import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:http_parser/http_parser.dart' show MediaType;
import 'dart:math';

import 'package:http/http.dart' as http;

import '../config.dart';
import '../models/account.dart';
import '../models/category.dart';
import '../models/giving.dart';
import '../models/help_request.dart';
import '../models/stats.dart';
import 'api.dart';

/// How a request uses the stored session.
enum _Auth {
  /// Sends the session header; a 401 means the session ended.
  session,

  /// Sign-in calls: no session header; a 401 is about the code, not a session.
  none,

  /// Logout: sends the session header, but a 401 must not trigger "session ended".
  revoke,
}

/// Talks to the Mutual Circle FastAPI backend.
///
/// Every screen is served by a real endpoint except donor email and Google
/// sign-in, marked `TODO(backend)` and listed in docs/BACKEND_NEEDS.md.
/// Nothing here logs request or response bodies,
/// phone numbers, codes or tokens.
///
/// Sessions: donors send the opaque session from `/donor-auth/otp/verify`
/// as `X-Donor-Session`; people asking for help send the token from
/// `/tokens/otp/verify` as `X-Token`. The app never builds or sends any
/// donor hash of its own.
class HttpApi implements Api {
  HttpApi({Uri? baseUri, http.Client? client, this.onUnauthorized})
    : _base = baseUri ?? AppConfig.baseUri(),
      _client = client ?? http.Client();

  final Uri _base;
  final http.Client _client;

  /// Called whenever the backend says the session is no longer valid.
  final void Function()? onUnauthorized;

  Session? _session;

  @override
  bool get isDemo => false;

  @override
  void useSession(Session? session) {
    if (session == null) _awaitingPhoto.clear();
    _session = session;
  }

  // ------------------------------------------------------------------
  // Plumbing
  // ------------------------------------------------------------------

  Map<String, String> _headers({
    bool json = true,
    bool idempotent = false,
    String? idempotencyKey,
    _Auth auth = _Auth.session,
  }) {
    final s = auth == _Auth.none ? null : _session;
    return {
      'Accept': 'application/json',
      if (json) 'Content-Type': 'application/json',
      if (s != null && s.role == Role.donor) 'X-Donor-Session': s.token,
      if (s != null && s.role == Role.requester) 'X-Token': s.token,
      if (idempotent) 'Idempotency-Key': idempotencyKey ?? _idempotencyKey(),
    };
  }

  static final _rand = Random.secure();

  static String _idempotencyKey() =>
      List.generate(16, (_) => _rand.nextInt(256).toRadixString(16).padLeft(2, '0')).join();

  Uri _uri(String path, [Map<String, String>? query]) {
    final basePath = _base.path.endsWith('/')
        ? _base.path.substring(0, _base.path.length - 1)
        : _base.path;
    return _base.replace(path: '$basePath$path', queryParameters: query);
  }

  Future<dynamic> _send(
    String method,
    String path, {
    Object? body,
    Map<String, String>? query,
    bool idempotent = false,
    String? idempotencyKey,
    _Auth auth = _Auth.session,
  }) async {
    final req = http.Request(method, _uri(path, query))
      ..headers.addAll(
        _headers(idempotent: idempotent, idempotencyKey: idempotencyKey, auth: auth),
      );
    if (body != null) req.body = jsonEncode(body);
    return _run(req, expireOn401: auth == _Auth.session);
  }

  Future<dynamic> _run(http.BaseRequest req, {bool expireOn401 = true}) async {
    final http.Response res;
    try {
      res = await http.Response.fromStream(
        await _client.send(req).timeout(AppConfig.requestTimeout),
      );
    } on TimeoutException {
      throw const ApiException(ApiErrorKind.timeout);
    } on SocketException {
      throw const ApiException(ApiErrorKind.offline);
    } on http.ClientException {
      throw const ApiException(ApiErrorKind.offline);
    } on HandshakeException {
      throw const ApiException(ApiErrorKind.offline);
    }
    final code = res.statusCode;
    if (code >= 200 && code < 300) {
      if (res.body.isEmpty) return null;
      try {
        return jsonDecode(utf8.decode(res.bodyBytes));
      } on FormatException {
        throw const ApiException(ApiErrorKind.server);
      }
    }
    final detail = _detail(res);
    switch (code) {
      case 401:
        if (!expireOn401) throw ApiException(ApiErrorKind.unauthorized, detail ?? '');
        onUnauthorized?.call();
        throw const ApiException(ApiErrorKind.unauthorized);
      case 403:
        throw ApiException(ApiErrorKind.unauthorized, detail);
      case 404:
        throw ApiException(ApiErrorKind.notFound, detail);
      case 405 || 501:
        throw const ApiException(ApiErrorKind.notAvailable);
      case 409:
        throw ApiException(ApiErrorKind.conflict, detail);
      case 422 || 400:
        throw ApiException(ApiErrorKind.invalid, detail);
      case 413:
        throw const ApiException(ApiErrorKind.invalid, 'That photo is too big. Try another one.');
      case 415:
        throw const ApiException(ApiErrorKind.invalid, 'Use a JPEG or PNG photo.');
      case 429:
        final wait = int.tryParse(res.headers['retry-after'] ?? '');
        throw ApiException(
          ApiErrorKind.rateLimited,
          detail,
          wait == null || wait <= 0 ? null : Duration(seconds: wait),
        );
      case 502 || 503:
        throw const ApiException(ApiErrorKind.server);
      default:
        throw ApiException(code >= 500 ? ApiErrorKind.server : ApiErrorKind.unknown);
    }
  }

  /// Short, user-safe message from the backend's error body
  /// (`{ok: false, reason, message?, status}`), if there is one.
  static String? _detail(http.Response res) {
    try {
      final j = jsonDecode(utf8.decode(res.bodyBytes));
      // Field errors are written for developers, not for people.
      if (j is! Map || j['errors'] != null) return null;
      for (final d in [j['message'], j['reason'], j['detail']]) {
        if (d is String && d.isNotEmpty && d.length <= 140) return d;
      }
    } on FormatException {
      return null;
    }
    return null;
  }

  static int _ksh(Object? pence) => ((pence as num?) ?? 0) ~/ 100;
  static int _int(Object? v) => (v as num?)?.toInt() ?? 0;
  static int _pence(int ksh) => ksh * 100;
  static int? _penceOrNull(int? ksh) => ksh == null ? null : ksh * 100;
  static DateTime _date(Object? v) => DateTime.tryParse(v as String? ?? '') ?? DateTime.now();

  Map<String, dynamic> _map(Object? v) =>
      v is Map<String, dynamic> ? v : throw const ApiException(ApiErrorKind.server);

  List<Map<String, dynamic>> _list(Object? v, String key) {
    final l = _map(v)[key];
    if (l is! List) return const [];
    return l.whereType<Map<String, dynamic>>().toList();
  }

  // ------------------------------------------------------------------
  // Sign-in codes (shared by donors and people asking for help)
  // ------------------------------------------------------------------

  /// Turns the backend's OTP errors into friendly, safe messages.
  /// Never echoes the phone number or the code.
  static ApiException _otpError(ApiException e) {
    final d = (e.detail ?? '').toLowerCase();
    switch (e.kind) {
      // A wrong code is a 401 when signing in and a 400 when changing phone,
      // where a 401 means the session ended.
      case ApiErrorKind.invalid when !d.contains('code'):
        return e;
      case ApiErrorKind.unauthorized || ApiErrorKind.invalid:
        return d.contains('expired')
            ? const ApiException(
                ApiErrorKind.codeExpired,
                'That code has expired. Tap "Resend code" for a new one.',
              )
            : const ApiException(
                ApiErrorKind.invalid,
                'That code is not right. Check the SMS and try again.',
              );
      case ApiErrorKind.rateLimited:
        if (d.contains('daily')) {
          return ApiException(
            ApiErrorKind.rateLimited,
            'Too many tries from this network today. Please try again tomorrow.',
            e.retryAfter,
          );
        }
        if (d.contains('attempts')) {
          return ApiException(
            ApiErrorKind.rateLimited,
            'Too many wrong tries, so that code is locked. Ask for a new code.',
            e.retryAfter,
          );
        }
        if (d.contains('wait')) {
          final wait = e.retryAfter ?? const Duration(seconds: 60);
          return ApiException(
            ApiErrorKind.rateLimited,
            'Please wait ${waitText(wait)} before asking for another code.',
            wait,
          );
        }
        if (d.contains('hour')) {
          final wait = e.retryAfter ?? const Duration(hours: 1);
          return ApiException(
            ApiErrorKind.rateLimited,
            'Too many codes asked for. Try again in ${waitText(wait)}.',
            wait,
          );
        }
        return ApiException(
          ApiErrorKind.rateLimited,
          e.retryAfter == null
              ? 'Too many tries. Please wait a little and try again.'
              : 'Too many tries. Try again in ${waitText(e.retryAfter!)}.',
          e.retryAfter,
        );
      case ApiErrorKind.server:
        return const ApiException(
          ApiErrorKind.server,
          'We could not send the code just now. Try again in a minute.',
        );
      default:
        return e;
    }
  }

  Future<Map<String, dynamic>> _otp(
    String path,
    Map<String, String> body, {
    _Auth auth = _Auth.none,
  }) async {
    try {
      final j = await _send('POST', path, body: body, auth: auth);
      return j is Map<String, dynamic> ? j : const {};
    } on ApiException catch (e) {
      // On a signed-in call a 401 is about the session, not the code.
      if (auth == _Auth.session && e.kind == ApiErrorKind.unauthorized) rethrow;
      throw _otpError(e);
    }
  }

  static String _tokenFrom(Map<String, dynamic> j, String key) {
    final t = j[key];
    if (t is! String || t.isEmpty) throw const ApiException(ApiErrorKind.server);
    return t;
  }

  // ------------------------------------------------------------------
  // Auth: donor
  // ------------------------------------------------------------------

  // POST /donor-auth/otp/request {phone} -> {ok, expires_in_seconds}
  @override
  Future<void> donorStartPhone({required String nickname, required String phone}) async {
    // The nickname is saved on the profile after the code is checked.
    await _otp('/donor-auth/otp/request', {'phone': '+254$phone'});
  }

  // POST /donor-auth/otp/verify {phone, code} -> {session_token, expires_at}
  @override
  Future<Session> donorVerifyPhone({required String phone, required String code}) async {
    final j = await _otp('/donor-auth/otp/verify', {'phone': '+254$phone', 'code': code});
    return Session(token: _tokenFrom(j, 'session_token'), role: Role.donor);
  }

  // TODO(backend): POST /auth/donor/email/start {nickname, email} -> 204.
  // The backend has no email sign-in yet; the screen shows "Coming soon".
  @override
  Future<void> donorStartEmail({required String nickname, required String email}) async =>
      throw const ApiException(ApiErrorKind.notAvailable);

  // TODO(backend): POST /auth/donor/email/verify {email, code} -> {token}
  @override
  Future<Session> donorVerifyEmail({required String email, required String code}) async =>
      throw const ApiException(ApiErrorKind.notAvailable);

  // TODO(backend): POST /auth/donor/google/start -> {url, state}.
  // The backend has no Google sign-in yet; the screen shows "Coming soon".
  @override
  Future<GoogleSignInStart> donorGoogleStart() async =>
      throw const ApiException(ApiErrorKind.notAvailable);

  // TODO(backend): POST /auth/donor/google/finish {state}
  //   -> 200 {token, needs_nickname} once Google has redirected back, 202 while waiting.
  @override
  Future<GoogleSignInResult?> donorGoogleFinish(String state) async =>
      throw const ApiException(ApiErrorKind.notAvailable);

  @override
  Future<DonorProfile> donorSetNickname(String nickname) async {
    final current = await getDonorProfile();
    final j = _map(
      await _send(
        'POST',
        '/donations/profile',
        body: {'display_name': nickname, 'opt_in_ledger': current.showOnLedger},
      ),
    );
    return DonorProfile(
      nickname: j['display_name'] as String? ?? nickname,
      email: current.email,
      showOnLedger: j['opt_in_ledger'] == true,
    );
  }

  // ------------------------------------------------------------------
  // Auth: requester
  // ------------------------------------------------------------------

  // POST /tokens/otp/request {phone} -> {ok, expires_in_seconds}
  @override
  Future<void> requesterStartPhone({required String nickname, required String phone}) async {
    // The nickname is saved on the profile after the code is checked.
    await _otp('/tokens/otp/request', {'phone': '+254$phone'});
  }

  // POST /tokens/otp/verify {phone, code} -> {token, session_token, expires_at}.
  // The app uses the session token: it ends after 30 days or at sign-out.
  // (POST /tokens hands out a token with no code; the app never uses it.)
  @override
  Future<Session> requesterVerifyPhone({required String phone, required String code}) async {
    final j = await _otp('/tokens/otp/verify', {'phone': '+254$phone', 'code': code});
    return Session(token: _tokenFrom(j, 'session_token'), role: Role.requester);
  }

  // PATCH /me {nickname} -> requester profile
  @override
  Future<RequesterProfile> requesterSetNickname(String nickname) async =>
      _requesterFrom(_map(await _send('PATCH', '/me', body: {'nickname': nickname})));

  // POST /me/phone/start {phone} -> {ok, expires_in_seconds}
  @override
  Future<void> requesterChangePhoneStart(String phone) async {
    await _otp('/me/phone/start', {'phone': '+254$phone'}, auth: _Auth.session);
  }

  // POST /me/phone/verify {phone, code} -> requester profile
  @override
  Future<RequesterProfile> requesterChangePhoneVerify({
    required String phone,
    required String code,
  }) async => _requesterFrom(
    await _otp('/me/phone/verify', {
      'phone': '+254$phone',
      'code': code,
    }, auth: _Auth.session),
  );

  // POST /donor-auth/logout or POST /tokens/logout: the session stops working
  // on the server.
  @override
  Future<void> signOut() async {
    final role = _session?.role;
    if (role == null) return;
    try {
      await _send(
        'POST',
        role == Role.donor ? '/donor-auth/logout' : '/tokens/logout',
        auth: _Auth.revoke,
      );
    } on ApiException {
      // Offline or already revoked: signing out locally still succeeds.
    }
  }

  // DELETE /donors/me or DELETE /me (409 while a request is in progress)
  @override
  Future<void> deleteAccount() async {
    final donor = _session?.role == Role.donor;
    try {
      await _send('DELETE', donor ? '/donors/me' : '/me');
    } on ApiException catch (e) {
      if (donor || e.kind != ApiErrorKind.conflict) rethrow;
      throw const ApiException(
        ApiErrorKind.conflict,
        'You have a request in progress. You can delete your account when it is finished.',
      );
    }
  }

  // ------------------------------------------------------------------
  // Donor
  // ------------------------------------------------------------------

  // GET /donations/profile. `email` stays empty until email sign-in exists.
  @override
  Future<DonorProfile> getDonorProfile() async {
    final j = _map(await _send('GET', '/donations/profile'));
    return DonorProfile(
      nickname: j['display_name'] as String? ?? '',
      email: j['email'] as String? ?? '',
      showOnLedger: j['opt_in_ledger'] == true,
    );
  }

  // POST /donations/profile
  @override
  Future<DonorProfile> setShowOnLedger(bool show) async {
    final current = await getDonorProfile();
    final j = _map(
      await _send(
        'POST',
        '/donations/profile',
        body: {'display_name': current.nickname, 'opt_in_ledger': show},
      ),
    );
    return current.copyWith(showOnLedger: j['opt_in_ledger'] == true);
  }

  // GET /donors/me/home -> {given_this_year_pence, families_helped, active_pledges}
  @override
  Future<DonorHome> getDonorHome() async {
    final j = _map(await _send('GET', '/donors/me/home'));
    return DonorHome(
      givenThisYear: _ksh(j['given_this_year_pence']),
      familiesHelped: _int(j['families_helped']),
      activePledges: _int(j['active_pledges']),
      week: await getCircleWeek(),
    );
  }

  // POST /donations {.., category | campaign_id, monthly} then POST /donations/{id}/pay.
  @override
  Future<CheckoutSession> startGift({
    required int amount,
    required GiveTarget target,
    required bool anonymous,
    required bool monthly,
  }) async {
    final created = _map(
      await _send(
        'POST',
        '/donations',
        idempotent: true,
        body: {
          'amount_pence': _pence(amount),
          'is_anonymous': anonymous,
          'opt_in_ledger': !anonymous,
          'category': target.category?.apiName,
          'campaign_id': target.campaignId,
          'monthly': monthly,
        },
      ),
    );
    final pay = _map(
      await _send('POST', '/donations/${created['id']}/pay', idempotent: true, body: {}),
    );
    final url = Uri.parse(pay['authorization_url'] as String);
    if (url.scheme != 'https') throw const ApiException(ApiErrorKind.server);
    return CheckoutSession(reference: pay['reference'] as String, checkoutUrl: url, amount: amount);
  }

  // GET /payments/verify/{reference}
  @override
  Future<PaymentResult> verifyPayment(String reference) async {
    final j = _map(await _send('GET', '/payments/verify/${Uri.encodeComponent(reference)}'));
    final status = switch (j['status']) {
      'paid' => PaymentStatus.paid,
      'failed' || 'reversed' => PaymentStatus.failed,
      _ => PaymentStatus.pending,
    };
    return PaymentResult(reference: reference, status: status, amount: _ksh(j['amount_pence']));
  }

  // GET /donations/mine
  @override
  Future<List<Receipt>> listReceipts() async {
    final rows = _list(await _send('GET', '/donations/mine'), 'donations');
    return [
      for (final r in rows)
        Receipt(
          id: r['id'] as String,
          reference: (r['reference'] ?? r['mpesa_receipt'] ?? (r['id'] as String).substring(0, 8))
              .toString()
              .toUpperCase(),
          amount: _ksh(r['amount_pence']),
          target: _targetFrom(r),
          createdAt: _date(r['created_at']),
          status: switch (r['status']) {
            'paid' => PaymentStatus.paid,
            'failed' || 'payment_failed' => PaymentStatus.failed,
            'refunded' => PaymentStatus.refunded,
            _ => PaymentStatus.pending,
          },
          anonymous: r['is_anonymous'] != false,
          monthly: r['monthly'] == true,
        ),
    ].where((r) => r.status != PaymentStatus.pending).toList();
  }

  GiveTarget _targetFrom(Map<String, dynamic> r) {
    final cat = HelpCategory.fromApi(r['category'] as String?);
    if (cat != null) return GiveTarget.category(cat);
    if (r['campaign_id'] is String) {
      return GiveTarget.campaign(
        r['campaign_id'] as String,
        r['campaign_title'] as String? ?? 'Campaign',
      );
    }
    return const GiveTarget.anywhere();
  }

  MonthlyPlan _planFrom(Map<String, dynamic> j) => MonthlyPlan(
    amount: _ksh(j['amount_pence']),
    target: _targetFrom(j),
    nextCharge: _date(j['next_charge_at']),
    paused: j['paused'] == true,
    automatic: j['automatic'] != false,
  );

  // GET /donors/me/monthly
  //   -> {amount_pence, category, campaign_id, next_charge_at, paused, automatic} | 404
  @override
  Future<MonthlyPlan?> getMonthlyPlan() async {
    try {
      return _planFrom(_map(await _send('GET', '/donors/me/monthly')));
    } on ApiException catch (e) {
      if (e.kind == ApiErrorKind.notFound) return null;
      rethrow;
    }
  }

  // PATCH /donors/me/monthly {amount_pence?, paused?}
  @override
  Future<MonthlyPlan> updateMonthlyPlan({int? amount, bool? paused}) async {
    final j = _map(
      await _send(
        'PATCH',
        '/donors/me/monthly',
        body: {'amount_pence': ?_penceOrNull(amount), 'paused': ?paused},
      ),
    );
    return _planFrom(j);
  }

  // DELETE /donors/me/monthly
  @override
  Future<void> cancelMonthlyPlan() async {
    await _send('DELETE', '/donors/me/monthly');
  }

  // GET /pledges/mine
  @override
  Future<List<Pledge>> listPledges() async {
    final rows = _list(await _send('GET', '/pledges/mine'), 'pledges');
    return [for (final r in rows) _pledgeFrom(r)];
  }

  Pledge _pledgeFrom(Map<String, dynamic> r) => Pledge(
    id: r['id'] as String,
    type: r['type'] == 'service_credit' ? PledgeType.serviceCredit : PledgeType.goods,
    description: r['description'] as String? ?? '',
    locality: r['locality'] as String? ?? '',
    status: PledgeStatus.fromApi(r['status'] as String?),
    createdAt: _date(r['created_at']),
    maxValue: r['max_value_pence'] == null ? null : _ksh(r['max_value_pence']),
  );

  // POST /pledges
  @override
  Future<Pledge> createPledge({
    required PledgeType type,
    required String description,
    required String locality,
    int? maxValue,
  }) async {
    final j = _map(
      await _send(
        'POST',
        '/pledges',
        body: {
          'type': type.apiName,
          'description': description,
          'locality': locality,
          'max_value_pence': ?_penceOrNull(maxValue),
        },
      ),
    );
    return _pledgeFrom(j);
  }

  // GET /donors/me/campaigns: like the public GET /campaigns, with live progress.
  @override
  Future<List<Campaign>> listCampaigns() async {
    final rows = _list(await _send('GET', '/donors/me/campaigns'), 'campaigns');
    return [
      for (final r in rows)
        Campaign(
          id: r['id'] as String,
          title: r['title'] as String? ?? '',
          goalText: r['cohortGoalText'] as String? ?? '',
          category: HelpCategory.fromApi(r['category'] as String?),
          target: (r['targetAmount'] as num?)?.toInt() ?? 0,
          pooled: (r['pooledAmount'] as num?)?.toInt() ?? 0,
          targetCount: (r['targetCount'] as num?)?.toInt() ?? 0,
          coveredCount: (r['coveredCount'] as num?)?.toInt() ?? 0,
          daysRemaining: (r['daysRemaining'] as num?)?.toInt() ?? 0,
          closed: r['isClosed'] == true,
        ),
    ];
  }

  // GET /donors/me/impact -> {total_pence, families_helped, by_category, badges}.
  // Circle counts come from public GET /stats/impact. The total donated
  // comes only from GET /stats/donated, which needs the donor session.
  @override
  Future<Impact> getImpact() async {
    final mine = _map(await _send('GET', '/donors/me/impact'));
    final circle = _map(await _send('GET', '/stats/impact'));
    final donated = _map(await _send('GET', '/stats/donated'));
    final byCategory = _map(mine['by_category']);
    final badges = _map(mine['badges']);
    final total = _ksh(mine['total_pence']);
    return Impact(
      myTotal: total,
      familiesHelped: _int(mine['families_helped']),
      byCategory: {for (final c in HelpCategory.values) c: _ksh(byCategory[c.apiName])},
      circleTotal: _ksh(donated['total_donated_pence']),
      circleFamilies:
          _int(circle['bundles_delivered']) +
          _int(circle['utility_meters_paid']) +
          _int(circle['student_terms_paid']),
      circleDonors: _int(donated['donor_count']),
      level: RecognitionLevel.forTotal(total),
      badges: ImpactBadge.all(
        firstGift: badges['first_gift'] == true,
        monthlyGiver: badges['monthly_giver'] == true,
        schoolFriend: badges['school_friend'] == true,
        circleKeeper: badges['circle_keeper'] == true,
      ),
    );
  }

  // ------------------------------------------------------------------
  // Requester
  // ------------------------------------------------------------------

  RequesterProfile _requesterFrom(Map<String, dynamic> j) => RequesterProfile(
    nickname: j['nickname'] as String? ?? '',
    phoneLocal: _visibleDigits(j['phone_masked'] as String? ?? ''),
    registered: j['registered'] == true,
    area: j['area'] as String?,
    householdSize: (j['household_size'] as num?)?.toInt(),
    mainNeed: HelpCategory.fromApi(j['main_need'] as String?),
  );

  /// "+254 712 ••• 678" -> "712678": all the app ever knows of the number.
  static String _visibleDigits(String masked) =>
      masked.replaceFirst('+254', '').replaceAll(RegExp(r'\D'), '');

  // GET /me -> {nickname, phone_masked, registered, area, household_size, main_need}
  @override
  Future<RequesterProfile> getRequesterProfile() async =>
      _requesterFrom(_map(await _send('GET', '/me')));

  // POST /me/registration {area, household_size, main_need, consent} -> profile
  @override
  Future<RequesterProfile> submitRegistration(Registration r) async {
    final j = _map(
      await _send(
        'POST',
        '/me/registration',
        body: {
          'area': r.area,
          'household_size': r.householdSize,
          'main_need': r.mainNeed.apiName,
          'consent': r.consent,
        },
      ),
    );
    return _requesterFrom(j);
  }

  // GET /me/helped -> {helped_total_pence, request_count}
  @override
  Future<int> getHelpedTotal() async =>
      _ksh(_map(await _send('GET', '/me/helped'))['helped_total_pence']);

  // GET /me/limits -> {limits: [{category, min_pence, max_pence, frequency, remaining}]}
  @override
  Future<List<CategoryLimit>> getLimits() async {
    final rows = _list(await _send('GET', '/me/limits'), 'limits');
    return [
      for (final r in rows)
        if (HelpCategory.fromApi(r['category'] as String?) case final c?)
          CategoryLimit(
            category: c,
            minAmount: _ksh(r['min_pence']),
            maxAmount: _ksh(r['max_pence']),
            frequency: r['frequency'] as String? ?? '',
            remaining: (r['remaining'] as num?)?.toInt() ?? 0,
          ),
    ];
  }

  static Locker _lockerFrom(Map<dynamic, dynamic> r) => Locker(
    id: r['id'] as String? ?? '',
    name: r['name'] as String? ?? '',
    area: r['area'] as String? ?? '',
    address: r['address'] as String? ?? '',
    hours: r['hours'] as String? ?? '',
  );

  // GET /lockers -> {lockers: [{id, name, area, address, hours}]}
  @override
  Future<List<Locker>> listLockers() async => [
    for (final r in _list(await _send('GET', '/lockers'), 'lockers')) _lockerFrom(r),
  ];

  /// Bills already sent whose photo did not arrive. Sending the same bill
  /// again, even with another photo, only sends the photo: the backend takes
  /// each bill once.
  final _awaitingPhoto = <(HelpCategory, String, int?), HelpRequest>{};

  /// One key per draft, so trying again after a lost reply cannot send the
  /// request twice.
  final _draftKeys = Expando<String>();

  Future<HelpRequest> _sendDraft(RequestDraft d, String path, Map<String, Object> body) async {
    final key = _draftKeys[d] ??= _idempotencyKey();
    final j = await _send('POST', path, idempotent: true, idempotencyKey: key, body: body);
    _draftKeys[d] = null;
    return _requestFrom(_map(j));
  }

  // POST /requests/swap, or POST /requests/pool then POST /requests/pool/{id}/evidence.
  @override
  Future<HelpRequest> submitRequest(RequestDraft d) async {
    if (d.category == HelpCategory.food) {
      return _sendDraft(d, '/requests/swap', {
        'bundle_category': d.bundle?.name ?? 'food',
        'locker_location': d.locker?.name ?? '',
        'locker_id': ?d.locker?.id,
        'household_size': ?d.householdSize,
      });
    }
    final bill = (d.category, _objectId(d), d.amount);
    final waiting = _awaitingPhoto[bill];
    final created = waiting ?? await _sendBillOnce(d);
    final photo = d.photoPath;
    if (photo != null) {
      _awaitingPhoto[bill] = created;
      final up = http.MultipartRequest(
        'POST',
        _uri('/requests/pool/${Uri.encodeComponent(created.id)}/evidence'),
      );
      up
        ..headers.addAll(_headers(json: false))
        ..files.add(kIsWeb ? http.MultipartFile.fromBytes('file', (await http.get(Uri.parse(photo))).bodyBytes, filename: 'photo.jpg', contentType: MediaType('image', 'jpeg')) : await http.MultipartFile.fromPath('file', photo));
      try {
        await _run(up);
      } on ApiException catch (e) {
        // On a second try this means the first photo did arrive, and only the
        // reply was lost.
        if (waiting == null || e.kind != ApiErrorKind.conflict) rethrow;
      }
      _awaitingPhoto.remove(bill);
    }
    return created;
  }

  /// Sends the bill. If the backend already has it and is still waiting for its
  /// photo (the app was closed before the photo went), returns that request.
  Future<HelpRequest> _sendBillOnce(RequestDraft d) async {
    try {
      return await _sendBill(d);
    } on ApiException catch (e) {
      if (e.kind != ApiErrorKind.rateLimited || d.photoPath == null) rethrow;
      for (final r in _list(await _send('GET', '/requests/mine'), 'requests')) {
        if (r['status'] == 'pending_evidence' &&
            r['category'] == d.category.apiName &&
            r['object_id_display'] == _objectId(d) &&
            r['amount_pence'] == _pence(d.amount ?? 0)) {
          return _requestFrom(r);
        }
      }
      rethrow;
    }
  }

  /// What the bill is for: the meter, admission or invoice number.
  static String _objectId(RequestDraft d) => d.category == HelpCategory.power
      ? d.meter ?? ''
      : (d.reference ?? '').toUpperCase();

  Future<HelpRequest> _sendBill(RequestDraft d) => _sendDraft(d, '/requests/pool', {
    'category': d.category.apiName,
    'hashed_object_id': _objectId(d),
    'amount_pence': _pence(d.amount ?? 0),
    'institution': ?d.institution,
  });

  HelpRequest _requestFrom(Map<String, dynamic> r) {
    final swap = r['type'] == 'swap';
    final category =
        HelpCategory.fromApi(r['category'] as String?) ??
        (swap ? HelpCategory.food : HelpCategory.power);
    final meta = r['metadata'] is Map<String, dynamic>
        ? r['metadata'] as Map<String, dynamic>
        : const <String, dynamic>{};
    final created = _date(r['created_at']);
    final timeline = {RequestStatus.sent: created};
    if (r['timeline'] case final List<dynamic> steps) {
      for (final t in steps.whereType<Map<String, dynamic>>()) {
        final at = DateTime.tryParse(t['at'] as String? ?? '');
        final status = RequestStatus.fromApi(t['status'] as String?, bundle: swap);
        // Several backend steps can be one step here: keep the first time.
        if (at != null) timeline.putIfAbsent(status, () => at);
      }
    }
    return HelpRequest(
      id: r['id'] as String,
      category: category,
      status: RequestStatus.fromApi(r['status'] as String?, bundle: swap),
      createdAt: created,
      amount: r['amount_pence'] == null || swap ? null : _ksh(r['amount_pence']),
      title: switch (category) {
        HelpCategory.food => FoodBundle.fromApi(
          (r['bundle_category'] ?? meta['bundle']) as String?,
        ).label,
        HelpCategory.power => 'KPLC tokens',
        _ => r['institution'] as String?,
      },
      reference: (swap ? r['locker_location'] ?? meta['location'] : r['object_id_display'])
          as String?,
      token: r['kplc_token'] as String?,
      declineReason: r['decline_reason'] as String?,
      pickupId: r['pickup_id'] as String?,
      timeline: [
        for (final e in timeline.entries) TimelineStep(status: e.key, at: e.value),
      ],
    );
  }

  // GET /requests/mine
  @override
  Future<List<HelpRequest>> listRequests() async {
    final rows = _list(await _send('GET', '/requests/mine'), 'requests');
    return [for (final r in rows) _requestFrom(r)];
  }

  // GET /requests/{id}: the same fields as the list.
  @override
  Future<HelpRequest> getRequest(String id) async =>
      _requestFrom(_map(await _send('GET', '/requests/${Uri.encodeComponent(id)}')));

  /// Shown in place of a PIN that has been used: the backend stops sending it.
  static const _usedPin = '••••••';

  // GET /pickups/mine -> {pickups: [{id, request_id, locker, bundle, pin, qr_payload, expires_at, collected}]}
  @override
  Future<List<Pickup>> listPickups() async => [
    for (final r in _list(await _send('GET', '/pickups/mine'), 'pickups'))
      Pickup(
        id: r['id'] as String,
        requestId: r['request_id'] as String? ?? '',
        locker: _lockerFrom(r['locker'] as Map? ?? const {}),
        bundle: FoodBundle.fromApi(r['bundle'] as String?),
        pin: r['pin'] as String? ?? _usedPin,
        qrData: r['qr_payload'] as String? ?? '',
        expiresAt: _date(r['expires_at']),
        collected: r['collected'] == true,
      ),
  ];

  // ------------------------------------------------------------------
  // Shared
  // ------------------------------------------------------------------

  // GET /ledger/public
  @override
  Future<LedgerPage> getLedger({int limit = 50}) async {
    final j = _map(await _send('GET', '/ledger/public', query: {'limit': '${min(limit, 100)}'}));
    return LedgerPage(
      entryCount: (j['entry_count'] as num?)?.toInt() ?? 0,
      chainOk: j['chain_ok'] == true,
      entries: [
        for (final e in _list(j, 'last_entries'))
          LedgerEntry(
            id: e['id'] as String,
            amount: _ksh(e['amount_pence']),
            category: HelpCategory.fromApi(e['category'] as String?),
            createdAt: _date(e['created_at']),
            hashPrefix: (e['entry_hash_prefix'] as String? ?? '').replaceAll('…', ''),
          ),
      ],
    );
  }

  // GET /stats/week -> {given_pence, families_helped, tokens_sent, bundles_collected}.
  // Donor session only, like every money-in figure.
  @override
  Future<CircleWeek> getCircleWeek() async {
    final j = _map(await _send('GET', '/stats/week'));
    return CircleWeek(
      given: _ksh(j['given_pence']),
      familiesHelped: _int(j['families_helped']),
      tokensSent: _int(j['tokens_sent']),
      bundlesCollected: _int(j['bundles_collected']),
    );
  }

  String get _inbox => _session?.role == Role.donor ? '/donors/me/notifications' : '/notifications';

  // GET /donors/me/notifications or GET /notifications/mine
  @override
  Future<List<AppNotification>> listNotifications() async {
    final path = _session?.role == Role.donor ? _inbox : '$_inbox/mine';
    return [
      for (final r in _list(await _send('GET', path), 'notifications'))
        AppNotification(
          id: r['id'] as String,
          title: r['title'] as String? ?? 'Update from Mutual Circle',
          body: r['content'] as String? ?? '',
          createdAt: _date(r['created_at']),
          kind:
              NotificationKind.values.asNameMap()[r['kind']] ?? NotificationKind.request,
          read: r['read_at'] != null,
        ),
    ];
  }

  // PATCH /donors/me/notifications/read-all or PATCH /notifications/read-all
  @override
  Future<void> markAllNotificationsRead() async {
    await _send('PATCH', '$_inbox/read-all');
  }

  // GET /helplines
  @override
  Future<List<Helpline>> listHelplines() async {
    final rows = _list(await _send('GET', '/helplines'), 'helplines');
    return [
      for (final r in rows)
        Helpline(
          name: r['name'] as String? ?? '',
          number: r['number'] as String? ?? '',
          description: r['sub'] as String? ?? '',
          crisis: const {'crisis', 'mental_health', 'emergency'}.contains(r['category']),
        ),
    ];
  }
}


