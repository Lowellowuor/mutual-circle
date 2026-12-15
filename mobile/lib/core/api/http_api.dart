import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:math';

import 'package:http/http.dart' as http;

import '../config.dart';
import '../models/account.dart';
import '../models/category.dart';
import '../models/giving.dart';
import '../models/help_request.dart';
import '../models/stats.dart';
import 'api.dart';
import 'mock_data.dart';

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
/// Endpoints that already exist are wired up. Endpoints the backend does
/// not have yet are marked `TODO(backend)` and listed in
/// docs/BACKEND_NEEDS.md. Nothing here logs request or response bodies,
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
  void useSession(Session? session) => _session = session;

  // ------------------------------------------------------------------
  // Plumbing
  // ------------------------------------------------------------------

  Map<String, String> _headers({
    bool json = true,
    bool idempotent = false,
    _Auth auth = _Auth.session,
  }) {
    final s = auth == _Auth.none ? null : _session;
    return {
      'Accept': 'application/json',
      if (json) 'Content-Type': 'application/json',
      if (s != null && s.role == Role.donor) 'X-Donor-Session': s.token,
      if (s != null && s.role == Role.requester) 'X-Token': s.token,
      if (idempotent) 'Idempotency-Key': _idempotencyKey(),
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
    _Auth auth = _Auth.session,
  }) async {
    final req = http.Request(method, _uri(path, query))
      ..headers.addAll(_headers(idempotent: idempotent, auth: auth));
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

  /// Short, user-safe message from a FastAPI error body, if there is one.
  static String? _detail(http.Response res) {
    try {
      final j = jsonDecode(res.body);
      final d = j is Map ? j['detail'] : null;
      if (d is String && d.length <= 140) return d;
      if (d is Map && d['reason'] is String) return d['reason'] as String;
    } on FormatException {
      return null;
    }
    return null;
  }

  static int _ksh(Object? pence) => ((pence as num?) ?? 0) ~/ 100;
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
      case ApiErrorKind.unauthorized:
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

  Future<Map<String, dynamic>> _otp(String path, Map<String, String> body) async {
    try {
      final j = await _send('POST', path, body: body, auth: _Auth.none);
      return j is Map<String, dynamic> ? j : const {};
    } on ApiException catch (e) {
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

  // Exists: POST /donor-auth/otp/request {phone} -> {ok, expires_in_seconds}
  @override
  Future<void> donorStartPhone({required String nickname, required String phone}) async {
    // The nickname is saved on the profile after the code is checked.
    await _otp('/donor-auth/otp/request', {'phone': '+254$phone'});
  }

  // Exists: POST /donor-auth/otp/verify {phone, code} -> {session_token, expires_at}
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

  // Exists: POST /tokens/otp/request {phone} -> {ok, expires_in_seconds}
  // (The backend keeps no nickname for people asking for help yet; see GET /me.)
  @override
  Future<void> requesterStartPhone({required String nickname, required String phone}) async {
    await _otp('/tokens/otp/request', {'phone': '+254$phone'});
  }

  // Exists: POST /tokens/otp/verify {phone, code} -> {token}
  // (POST /tokens hands out a token with no code; the app never uses it.)
  @override
  Future<Session> requesterVerifyPhone({required String phone, required String code}) async {
    final j = await _otp('/tokens/otp/verify', {'phone': '+254$phone', 'code': code});
    return Session(token: _tokenFrom(j, 'token'), role: Role.requester);
  }

  // TODO(backend): POST /me/phone/start {phone} -> 204
  @override
  Future<void> requesterChangePhoneStart(String phone) async {
    await _send('POST', '/me/phone/start', body: {'phone': '+254$phone'});
  }

  // TODO(backend): POST /me/phone/verify {phone, code} -> requester profile
  @override
  Future<RequesterProfile> requesterChangePhoneVerify({
    required String phone,
    required String code,
  }) async {
    final j = _map(
      await _send('POST', '/me/phone/verify', body: {'phone': '+254$phone', 'code': code}),
    );
    return _requesterFrom(j);
  }

  // Donors: POST /donor-auth/logout (X-Donor-Session) revokes the session.
  // TODO(backend): a revoke route for requester X-Tokens. They are derived
  // from the phone number today, so there is nothing to revoke server-side;
  // the app forgets the token.
  @override
  Future<void> signOut() async {
    final s = _session;
    if (s == null || s.role != Role.donor) return;
    try {
      await _send('POST', '/donor-auth/logout', auth: _Auth.revoke);
    } on ApiException {
      // Offline or already revoked: signing out locally still succeeds.
    }
  }

  // TODO(backend): DELETE /me -> 204 (deletes the account and its personal data)
  @override
  Future<void> deleteAccount() async {
    await _send('DELETE', '/me');
  }

  // ------------------------------------------------------------------
  // Donor
  // ------------------------------------------------------------------

  // Exists: GET /donations/profile. TODO(backend): add `email` to the response.
  @override
  Future<DonorProfile> getDonorProfile() async {
    final j = _map(await _send('GET', '/donations/profile'));
    return DonorProfile(
      nickname: j['display_name'] as String? ?? '',
      email: j['email'] as String? ?? '',
      showOnLedger: j['opt_in_ledger'] == true,
    );
  }

  // Exists: POST /donations/profile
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

  // TODO(backend): GET /donors/me/home -> {given_this_year_pence, families_helped, active_pledges}
  // Falls back to adding up /donations/mine and /pledges/mine.
  @override
  Future<DonorHome> getDonorHome() async {
    final week = await getCircleWeek();
    final receipts = await listReceipts();
    final pledges = await listPledges();
    final year = DateTime.now().year;
    final given = receipts
        .where((r) => r.status == PaymentStatus.paid && r.createdAt.year == year)
        .fold(0, (a, r) => a + r.amount);
    return DonorHome(
      givenThisYear: given,
      familiesHelped: 0,
      activePledges: pledges.where((p) => p.isActive).length,
      week: week,
    );
  }

  // Exists: POST /donations then POST /donations/{id}/pay.
  // TODO(backend): accept `category`, `campaign_id` and `monthly` on POST /donations.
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

  // Exists: GET /payments/verify/{reference}
  @override
  Future<PaymentResult> verifyPayment(String reference) async {
    final j = _map(await _send('GET', '/payments/verify/${Uri.encodeComponent(reference)}'));
    final status = switch (j['status']) {
      'paid' => PaymentStatus.paid,
      'failed' || 'abandoned' || 'reversed' => PaymentStatus.failed,
      _ => PaymentStatus.pending,
    };
    return PaymentResult(reference: reference, status: status, amount: _ksh(j['amount_pence']));
  }

  // Exists: GET /donations/mine. TODO(backend): add reference, category, campaign, monthly.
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
            'failed' => PaymentStatus.failed,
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

  // TODO(backend): GET /donors/me/monthly -> {amount_pence, category, campaign_id, next_charge_at, paused} | 404
  @override
  Future<MonthlyPlan?> getMonthlyPlan() async {
    try {
      final j = _map(await _send('GET', '/donors/me/monthly'));
      return MonthlyPlan(
        amount: _ksh(j['amount_pence']),
        target: _targetFrom(j),
        nextCharge: _date(j['next_charge_at']),
        paused: j['paused'] == true,
      );
    } on ApiException catch (e) {
      if (e.kind == ApiErrorKind.notFound) return null;
      rethrow;
    }
  }

  // TODO(backend): PATCH /donors/me/monthly {amount_pence?, paused?}
  @override
  Future<MonthlyPlan> updateMonthlyPlan({int? amount, bool? paused}) async {
    final j = _map(
      await _send(
        'PATCH',
        '/donors/me/monthly',
        body: {'amount_pence': ?_penceOrNull(amount), 'paused': ?paused},
      ),
    );
    return MonthlyPlan(
      amount: _ksh(j['amount_pence']),
      target: _targetFrom(j),
      nextCharge: _date(j['next_charge_at']),
      paused: j['paused'] == true,
    );
  }

  // TODO(backend): DELETE /donors/me/monthly
  @override
  Future<void> cancelMonthlyPlan() async {
    await _send('DELETE', '/donors/me/monthly');
  }

  // Exists: GET /pledges/mine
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

  // Exists: POST /pledges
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

  // Exists: GET /campaigns. TODO(backend): add `category` to each campaign.
  @override
  Future<List<Campaign>> listCampaigns() async {
    final rows = _list(await _send('GET', '/campaigns'), 'campaigns');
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

  // TODO(backend): GET /donors/me/impact -> {total_pence, families_helped,
  //   by_category: {utility: pence, ...}, level, badges}
  // Circle counts come from public GET /stats/impact. The total donated
  // comes only from GET /stats/donated, which needs the donor session.
  @override
  Future<Impact> getImpact() async {
    final circle = _map(await _send('GET', '/stats/impact'));
    final donated = _map(await _send('GET', '/stats/donated'));
    final receipts = await listReceipts();
    final paid = receipts.where((r) => r.status == PaymentStatus.paid);
    final total = paid.fold(0, (a, r) => a + r.amount);
    final byCat = <HelpCategory, int>{for (final c in HelpCategory.values) c: 0};
    for (final r in paid) {
      final c = r.target.category;
      if (c != null) byCat[c] = byCat[c]! + r.amount;
    }
    final families =
        ((circle['bundles_delivered'] as num?) ?? 0) +
        ((circle['utility_meters_paid'] as num?) ?? 0) +
        ((circle['student_terms_paid'] as num?) ?? 0);
    return Impact(
      myTotal: total,
      familiesHelped: 0,
      byCategory: byCat,
      circleTotal: _ksh(donated['total_donated_pence']),
      circleFamilies: families.toInt(),
      circleDonors: (donated['donor_count'] as num?)?.toInt() ?? 0,
      level: MockData.level(total),
      badges: MockData.badges(total),
    );
  }

  // ------------------------------------------------------------------
  // Requester
  // ------------------------------------------------------------------

  RequesterProfile _requesterFrom(Map<String, dynamic> j) => RequesterProfile(
    nickname: j['nickname'] as String? ?? '',
    phoneLocal: (j['phone_last9'] ?? j['phone_masked'] ?? '') as String,
    registered: j['registered'] == true,
    area: j['area'] as String?,
    householdSize: (j['household_size'] as num?)?.toInt(),
    mainNeed: HelpCategory.fromApi(j['main_need'] as String?),
  );

  // TODO(backend): GET /me -> {nickname, phone_masked, registered, area, household_size, main_need}
  @override
  Future<RequesterProfile> getRequesterProfile() async =>
      _requesterFrom(_map(await _send('GET', '/me')));

  // Household size: POST /requests/household exists.
  // TODO(backend): POST /me/registration {area, household_size, main_need, consent}
  @override
  Future<RequesterProfile> submitRegistration(Registration r) async {
    await _send('POST', '/requests/household', body: {'household_size': r.householdSize});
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

  // TODO(backend): GET /me/limits -> {limits: [{category, min_pence, max_pence, frequency, remaining}]}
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

  // TODO(backend): GET /lockers -> {lockers: [{id, name, area, address, hours}]}
  @override
  Future<List<Locker>> listLockers() async {
    final rows = _list(await _send('GET', '/lockers'), 'lockers');
    return [
      for (final r in rows)
        Locker(
          id: r['id'] as String,
          name: r['name'] as String? ?? '',
          area: r['area'] as String? ?? '',
          address: r['address'] as String? ?? '',
          hours: r['hours'] as String? ?? '',
        ),
    ];
  }

  // Exists: POST /requests/swap, POST /requests/pool, POST /requests/pool/{id}/evidence.
  @override
  Future<HelpRequest> submitRequest(RequestDraft d) async {
    if (d.category == HelpCategory.food) {
      final j = _map(
        await _send(
          'POST',
          '/requests/swap',
          idempotent: true,
          body: {
            'bundle_category': d.bundle?.name ?? 'food',
            'locker_location': d.locker?.id ?? '',
          },
        ),
      );
      return _requestFrom(j);
    }
    final objectId = switch (d.category) {
      HelpCategory.power => d.meter ?? '',
      _ => (d.reference ?? '').toUpperCase(),
    };
    final j = _map(
      await _send(
        'POST',
        '/requests/pool',
        idempotent: true,
        body: {
          'category': d.category.apiName,
          'hashed_object_id': objectId,
          'amount_pence': _pence(d.amount ?? 0),
          // TODO(backend): store the school / hospital name.
          'institution': d.institution,
        },
      ),
    );
    final created = _requestFrom(j);
    final photo = d.photoPath;
    if (photo != null && j['status'] == 'pending_evidence') {
      final up = http.MultipartRequest('POST', _uri('/requests/pool/${created.id}/evidence'))
        ..headers.addAll(_headers(json: false))
        ..files.add(await http.MultipartFile.fromPath('file', photo));
      await _run(up);
    }
    return created;
  }

  HelpRequest _requestFrom(Map<String, dynamic> r) {
    final status = RequestStatus.fromApi(r['status'] as String?);
    final created = _date(r['created_at']);
    final cat =
        HelpCategory.fromApi(r['category'] as String?) ??
        (r['type'] == 'swap' ? HelpCategory.food : HelpCategory.power);
    final meta = r['metadata'] is Map<String, dynamic>
        ? r['metadata'] as Map<String, dynamic>
        : null;
    final timeline = r['timeline'] is List
        ? [
            for (final t in (r['timeline'] as List).whereType<Map<String, dynamic>>())
              TimelineStep(
                status: RequestStatus.fromApi(t['status'] as String?),
                at: DateTime.tryParse(t['at'] as String? ?? ''),
              ),
          ]
        : [
            // TODO(backend): return `timeline` with a timestamp per step.
            for (var i = 0; i <= status.step; i++)
              TimelineStep(
                status: [
                  RequestStatus.sent,
                  RequestStatus.checking,
                  RequestStatus.approved,
                  status,
                ][i],
                at: i == 0 ? created : null,
              ),
          ];
    return HelpRequest(
      id: r['id'] as String,
      category: cat,
      status: status,
      createdAt: created,
      amount: r['amount_pence'] == null ? null : _ksh(r['amount_pence']),
      title: (r['title'] ?? r['institution'] ?? meta?['institution']) as String?,
      reference: (r['object_id_display'] ?? r['locker_location']) as String?,
      token: r['kplc_token'] as String?,
      units: r['kplc_units'] as String?,
      declineReason: r['decline_reason'] as String?,
      pickupId: r['pickup_id'] as String?,
      timeline: timeline,
    );
  }

  // Exists: GET /requests/mine
  @override
  Future<List<HelpRequest>> listRequests() async {
    final rows = _list(await _send('GET', '/requests/mine'), 'requests');
    return [for (final r in rows) _requestFrom(r)];
  }

  // TODO(backend): GET /requests/{id} (with timeline, kplc_token, decline_reason).
  @override
  Future<HelpRequest> getRequest(String id) async =>
      _requestFrom(_map(await _send('GET', '/requests/${Uri.encodeComponent(id)}')));

  // TODO(backend): GET /pickups/mine -> {pickups: [{id, request_id, locker, bundle, pin, qr_payload, expires_at, collected}]}
  @override
  Future<List<Pickup>> listPickups() async {
    final rows = _list(await _send('GET', '/pickups/mine'), 'pickups');
    return [
      for (final r in rows)
        Pickup(
          id: r['id'] as String,
          requestId: r['request_id'] as String? ?? '',
          locker: Locker(
            id: (r['locker'] as Map?)?['id'] as String? ?? '',
            name: (r['locker'] as Map?)?['name'] as String? ?? '',
            area: (r['locker'] as Map?)?['area'] as String? ?? '',
            address: (r['locker'] as Map?)?['address'] as String? ?? '',
            hours: (r['locker'] as Map?)?['hours'] as String? ?? '',
          ),
          bundle: r['bundle'] == 'hygiene' ? FoodBundle.hygiene : FoodBundle.food,
          pin: r['pin'] as String? ?? '',
          qrData: r['qr_payload'] as String? ?? '',
          expiresAt: _date(r['expires_at']),
          collected: r['collected'] == true,
        ),
    ];
  }

  // ------------------------------------------------------------------
  // Shared
  // ------------------------------------------------------------------

  // Exists: GET /ledger/public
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
            nickname: e['display_name'] as String?,
          ),
      ],
    );
  }

  // Exists in part: GET /stats/impact (all time counts) and, for donors,
  // GET /stats/donated (all time total). Only donor screens use this.
  // TODO(backend): GET /stats/week -> {given_pence, families_helped, tokens_sent, bundles_collected}
  @override
  Future<CircleWeek> getCircleWeek() async {
    try {
      final j = _map(await _send('GET', '/stats/week'));
      return CircleWeek(
        given: _ksh(j['given_pence']),
        familiesHelped: (j['families_helped'] as num?)?.toInt() ?? 0,
        tokensSent: (j['tokens_sent'] as num?)?.toInt() ?? 0,
        bundlesCollected: (j['bundles_collected'] as num?)?.toInt() ?? 0,
      );
    } on ApiException catch (e) {
      if (e.kind != ApiErrorKind.notFound) rethrow;
      final j = _map(await _send('GET', '/stats/impact'));
      final tokens = (j['utility_meters_paid'] as num?)?.toInt() ?? 0;
      final bundles = (j['bundles_delivered'] as num?)?.toInt() ?? 0;
      final students = (j['student_terms_paid'] as num?)?.toInt() ?? 0;
      final donated = _session?.role == Role.donor
          ? _map(await _send('GET', '/stats/donated'))
          : const <String, dynamic>{};
      return CircleWeek(
        given: _ksh(donated['total_donated_pence']),
        familiesHelped: tokens + bundles + students,
        tokensSent: tokens,
        bundlesCollected: bundles,
      );
    }
  }

  // Exists for requesters: GET /notifications/mine.
  // TODO(backend): accept donor sessions; add `title` and `kind` to each item.
  @override
  Future<List<AppNotification>> listNotifications() async {
    final rows = _list(await _send('GET', '/notifications/mine'), 'notifications');
    return [
      for (final r in rows)
        AppNotification(
          id: r['id'] as String,
          title: r['title'] as String? ?? _titleFor(r['template'] as String?),
          body: r['content'] as String? ?? '',
          createdAt: _date(r['created_at']),
          kind: switch (r['kind'] ?? r['template']) {
            'collected' || 'pin_issued' || 'pickup' => NotificationKind.pickup,
            'kplc_token' || 'token' => NotificationKind.token,
            'payment' => NotificationKind.payment,
            'circle' => NotificationKind.circle,
            _ => NotificationKind.request,
          },
          read: r['read_at'] != null,
        ),
    ];
  }

  static String _titleFor(String? template) => switch (template) {
    'collected' => 'Collected',
    'pin_issued' => 'Your bundle is ready',
    'kplc_token' => 'Your token is here',
    'rejected' => 'About your request',
    _ => 'Update on your request',
  };

  // Exists: PATCH /notifications/read-all
  @override
  Future<void> markAllNotificationsRead() async {
    await _send('PATCH', '/notifications/read-all');
  }

  // Exists: GET /helplines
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
