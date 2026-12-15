import 'dart:math';

import '../models/account.dart';
import '../models/category.dart';
import '../models/giving.dart';
import '../models/help_request.dart';
import '../models/stats.dart';
import 'api.dart';
import 'mock_data.dart';

/// In-memory backend used in demo mode. Short delays make loading states
/// visible. The demo verification code is [MockData.demoCode].
class MockApi implements Api {
  MockApi({this.latency = const Duration(milliseconds: 650), DateTime Function()? clock})
    : _clock = clock ?? DateTime.now;

  final Duration latency;
  final DateTime Function() _clock;
  final _rand = Random();

  String? _token;
  DonorProfile? _donor;
  RequesterProfile? _requester;
  String? _pendingNickname;
  MonthlyPlan? _plan;
  List<Receipt>? _receipts;
  List<Pledge>? _pledges;
  List<HelpRequest>? _requests;
  List<Pickup>? _pickups;
  final Set<String> _readNotifications = {};
  final Map<String, int> _checkouts = {};
  bool _planCancelled = false;

  DateTime get _now => _clock();

  @override
  bool get isDemo => true;

  @override
  void useSession(Session? session) => _token = session?.token;

  Future<void> _wait([double factor = 1]) => latency == Duration.zero
      ? Future<void>.value()
      : Future.delayed(Duration(milliseconds: (latency.inMilliseconds * factor).round()));

  String _id(String prefix) =>
      '$prefix-${_rand.nextInt(1 << 32).toRadixString(16).padLeft(8, '0')}';

  void _checkCode(String code) {
    if (code != MockData.demoCode) {
      throw const ApiException(ApiErrorKind.invalid, 'That code is not right. Try again.');
    }
  }

  void _requireSession(Role role) {
    final t = _token;
    if (t == null) throw const ApiException(ApiErrorKind.unauthorized);
    final ok = role == Role.donor ? t.startsWith('demo-donor') : t.startsWith('demo-req');
    if (!ok) throw const ApiException(ApiErrorKind.unauthorized);
  }

  bool get _isDonor => _token?.startsWith('demo-donor') ?? false;

  // ---------------- Auth ----------------

  @override
  Future<void> donorStartPhone({required String nickname, required String phone}) async {
    await _wait();
    _pendingNickname = nickname.trim();
  }

  @override
  Future<Session> donorVerifyPhone({required String phone, required String code}) async {
    await _wait();
    _checkCode(code);
    _donor ??= DonorProfile(nickname: _pendingNickname ?? '', email: '', memberSince: _now);
    _token = 'demo-donor-${_rand.nextInt(99999)}';
    return Session(token: _token!, role: Role.donor);
  }

  @override
  Future<void> donorStartEmail({required String nickname, required String email}) async {
    await _wait();
    _pendingNickname = nickname.trim();
    _donor = DonorProfile(nickname: nickname.trim(), email: email.trim(), memberSince: _now);
  }

  @override
  Future<Session> donorVerifyEmail({required String email, required String code}) async {
    await _wait();
    _checkCode(code);
    _donor ??= DonorProfile(nickname: _pendingNickname ?? 'Friend', email: email);
    _token = 'demo-donor-${_rand.nextInt(99999)}';
    return Session(token: _token!, role: Role.donor);
  }

  @override
  Future<GoogleSignInStart> donorGoogleStart() async {
    await _wait(0.5);
    return GoogleSignInStart(
      url: Uri.parse('https://accounts.google.com/'),
      state: _id('g'),
      isDemo: true,
    );
  }

  @override
  Future<GoogleSignInResult?> donorGoogleFinish(String state) async {
    await _wait();
    _token = 'demo-donor-${_rand.nextInt(99999)}';
    _donor = DonorProfile(nickname: '', email: 'you@gmail.com', memberSince: _now);
    return GoogleSignInResult(
      session: Session(token: _token!, role: Role.donor),
      needsNickname: true,
    );
  }

  @override
  Future<DonorProfile> donorSetNickname(String nickname) async {
    _requireSession(Role.donor);
    await _wait();
    _donor = DonorProfile(
      nickname: nickname.trim(),
      email: _donor?.email ?? '',
      showOnLedger: _donor?.showOnLedger ?? false,
      memberSince: _donor?.memberSince ?? _now,
    );
    return _donor!;
  }

  @override
  Future<void> requesterStartPhone({required String nickname, required String phone}) async {
    await _wait();
    _pendingNickname = nickname.trim();
    _requester = RequesterProfile(nickname: nickname.trim(), phoneLocal: phone);
  }

  @override
  Future<Session> requesterVerifyPhone({required String phone, required String code}) async {
    await _wait();
    _checkCode(code);
    _requester ??= RequesterProfile(nickname: _pendingNickname ?? 'Friend', phoneLocal: phone);
    _token = 'demo-req-${_rand.nextInt(99999)}';
    return Session(token: _token!, role: Role.requester);
  }

  @override
  Future<RequesterProfile> requesterSetNickname(String nickname) async {
    final p = await getRequesterProfile();
    return _requester = p.copyWith(nickname: nickname.trim());
  }

  @override
  Future<void> requesterChangePhoneStart(String phone) async {
    _requireSession(Role.requester);
    await _wait();
  }

  @override
  Future<RequesterProfile> requesterChangePhoneVerify({
    required String phone,
    required String code,
  }) async {
    _requireSession(Role.requester);
    await _wait();
    _checkCode(code);
    _requester = (await getRequesterProfile()).copyWith(phoneLocal: phone);
    return _requester!;
  }

  @override
  Future<void> signOut() async {
    await _wait(0.4);
    _token = null;
  }

  @override
  Future<void> deleteAccount() async {
    await _wait();
    _token = null;
    _donor = null;
    _requester = null;
    _plan = null;
    _receipts = null;
    _pledges = null;
    _requests = null;
    _pickups = null;
  }

  // ---------------- Donor ----------------

  @override
  Future<DonorProfile> getDonorProfile() async {
    _requireSession(Role.donor);
    await _wait(0.4);
    return _donor ??= DonorProfile(
      nickname: 'Kijani',
      email: 'kijani@example.com',
      memberSince: _now,
    );
  }

  @override
  Future<DonorProfile> setShowOnLedger(bool show) async {
    final p = await getDonorProfile();
    _donor = p.copyWith(showOnLedger: show);
    return _donor!;
  }

  List<Receipt> get _allReceipts => _receipts ??= MockData.receipts(_now);

  int get _paidThisYear => _allReceipts
      .where((r) => r.status == PaymentStatus.paid && r.createdAt.year == _now.year)
      .fold(0, (a, r) => a + r.amount);

  @override
  Future<DonorHome> getDonorHome() async {
    _requireSession(Role.donor);
    await _wait();
    final given = _paidThisYear;
    return DonorHome(
      givenThisYear: given,
      familiesHelped: (given / 850).floor(),
      activePledges: (_pledges ??= MockData.pledges(_now)).where((p) => p.isActive).length,
      week: MockData.week,
    );
  }

  @override
  Future<CheckoutSession> startGift({
    required int amount,
    required GiveTarget target,
    required bool anonymous,
    required bool monthly,
  }) async {
    _requireSession(Role.donor);
    await _wait();
    final ref = 'MC-${_rand.nextInt(1 << 30).toRadixString(36).toUpperCase().padLeft(6, '0')}';
    _checkouts[ref] = amount;
    _allReceipts.insert(
      0,
      Receipt(
        id: _id('rc'),
        reference: ref,
        amount: amount,
        target: target,
        createdAt: _now,
        status: PaymentStatus.pending,
        anonymous: anonymous,
        monthly: monthly,
      ),
    );
    if (monthly) {
      _planCancelled = false;
      _plan = MonthlyPlan(
        amount: amount,
        target: target,
        nextCharge: DateTime(_now.year, _now.month + 1, _now.day),
      );
    }
    return CheckoutSession(
      reference: ref,
      checkoutUrl: Uri.parse('https://checkout.paystack.com/demo'),
      amount: amount,
      isDemo: true,
    );
  }

  @override
  Future<PaymentResult> verifyPayment(String reference) async {
    _requireSession(Role.donor);
    await _wait(1.6);
    final amount = _checkouts[reference];
    if (amount == null) throw const ApiException(ApiErrorKind.notFound, 'Payment not found.');
    final i = _allReceipts.indexWhere((r) => r.reference == reference);
    if (i >= 0) {
      final r = _allReceipts[i];
      _allReceipts[i] = Receipt(
        id: r.id,
        reference: r.reference,
        amount: r.amount,
        target: r.target,
        createdAt: r.createdAt,
        status: PaymentStatus.paid,
        anonymous: r.anonymous,
        monthly: r.monthly,
      );
    }
    return PaymentResult(reference: reference, status: PaymentStatus.paid, amount: amount);
  }

  @override
  Future<List<Receipt>> listReceipts() async {
    _requireSession(Role.donor);
    await _wait();
    return List.unmodifiable(_allReceipts.where((r) => r.status != PaymentStatus.pending));
  }

  @override
  Future<MonthlyPlan?> getMonthlyPlan() async {
    _requireSession(Role.donor);
    await _wait(0.6);
    if (_planCancelled) return _plan;
    return _plan ??= MonthlyPlan(
      amount: 1000,
      target: const GiveTarget.category(HelpCategory.food),
      nextCharge: _now.add(const Duration(days: 27)),
    );
  }

  @override
  Future<MonthlyPlan> updateMonthlyPlan({int? amount, bool? paused}) async {
    final plan = await getMonthlyPlan();
    if (plan == null) throw const ApiException(ApiErrorKind.notFound, 'No monthly gift.');
    _plan = plan.copyWith(amount: amount, paused: paused);
    return _plan!;
  }

  @override
  Future<void> cancelMonthlyPlan() async {
    _requireSession(Role.donor);
    await _wait();
    _plan = null;
    _planCancelled = true;
  }

  @override
  Future<List<Pledge>> listPledges() async {
    _requireSession(Role.donor);
    await _wait();
    return List.unmodifiable(_pledges ??= MockData.pledges(_now));
  }

  @override
  Future<Pledge> createPledge({
    required PledgeType type,
    required String description,
    required String locality,
    int? maxValue,
  }) async {
    _requireSession(Role.donor);
    await _wait();
    final p = Pledge(
      id: _id('pl'),
      type: type,
      description: description.trim(),
      locality: locality.trim(),
      status: PledgeStatus.awaitingMatch,
      createdAt: _now,
      maxValue: maxValue,
    );
    (_pledges ??= MockData.pledges(_now)).insert(0, p);
    return p;
  }

  @override
  Future<List<Campaign>> listCampaigns() async {
    await _wait();
    return MockData.campaigns();
  }

  @override
  Future<Impact> getImpact() async {
    _requireSession(Role.donor);
    await _wait();
    final paid = _allReceipts.where((r) => r.status == PaymentStatus.paid);
    final total = paid.fold(0, (a, r) => a + r.amount);
    final byCat = <HelpCategory, int>{for (final c in HelpCategory.values) c: 0};
    for (final r in paid) {
      final c = r.target.category;
      if (c != null) {
        byCat[c] = byCat[c]! + r.amount;
      } else {
        // Gifts to "anywhere" or campaigns are spread across the circle.
        final share = r.amount ~/ 4;
        for (final k in HelpCategory.values) {
          byCat[k] = byCat[k]! + share;
        }
      }
    }
    return Impact(
      myTotal: total,
      familiesHelped: (total / 850).floor(),
      byCategory: byCat,
      circleTotal: 4812300,
      circleFamilies: 2864,
      circleDonors: 1137,
      level: RecognitionLevel.forTotal(total),
      badges: MockData.badges(total),
    );
  }

  // ---------------- Requester ----------------

  @override
  Future<RequesterProfile> getRequesterProfile() async {
    _requireSession(Role.requester);
    await _wait(0.4);
    return _requester ??= const RequesterProfile(
      nickname: 'Baraka',
      phoneLocal: '712345678',
      registered: true,
      area: 'Kibera',
      householdSize: 4,
      mainNeed: HelpCategory.food,
    );
  }

  @override
  Future<RequesterProfile> submitRegistration(Registration r) async {
    final p = await getRequesterProfile();
    await _wait();
    if (!r.consent) {
      throw const ApiException(ApiErrorKind.invalid, 'Consent is needed to continue.');
    }
    _requester = p.copyWith(
      registered: true,
      area: r.area,
      householdSize: r.householdSize,
      mainNeed: r.mainNeed,
    );
    return _requester!;
  }

  @override
  Future<int> getHelpedTotal() async {
    _requireSession(Role.requester);
    await _wait(0.4);
    return helpedTotal(_allRequests);
  }

  @override
  Future<List<CategoryLimit>> getLimits() async {
    await _wait(0.6);
    return MockData.limits;
  }

  @override
  Future<List<Locker>> listLockers() async {
    await _wait(0.6);
    return MockData.lockers;
  }

  List<HelpRequest> get _allRequests => _requests ??= _seedRequests();

  List<HelpRequest> _seedRequests() {
    final n = _now;
    List<TimelineStep> steps(List<(RequestStatus, int)> s) => [
      for (final e in s)
        TimelineStep(
          status: e.$1,
          at: n.subtract(Duration(hours: e.$2)),
        ),
    ];
    _pickups = [
      Pickup(
        id: 'pk-1',
        requestId: 'rq-food',
        locker: MockData.lockers[1],
        bundle: FoodBundle.food,
        pin: '483920',
        qrData: 'MC-PICKUP:pk-1:483920',
        expiresAt: n.add(const Duration(hours: 46, minutes: 12)),
      ),
    ];
    return [
      HelpRequest(
        id: 'rq-food',
        category: HelpCategory.food,
        status: RequestStatus.ready,
        createdAt: n.subtract(const Duration(hours: 20)),
        title: 'Food bundle',
        reference: 'Chui Locker Kibera Drive',
        pickupId: 'pk-1',
        timeline: steps([
          (RequestStatus.sent, 20),
          (RequestStatus.checking, 19),
          (RequestStatus.approved, 6),
          (RequestStatus.ready, 2),
        ]),
      ),
      HelpRequest(
        id: 'rq-power',
        category: HelpCategory.power,
        status: RequestStatus.paid,
        createdAt: n.subtract(const Duration(days: 4)),
        amount: 500,
        title: 'KPLC tokens',
        reference: '37123456789',
        token: '48201937465029184736',
        units: '21.4 kWh',
        timeline: steps([
          (RequestStatus.sent, 98),
          (RequestStatus.checking, 97),
          (RequestStatus.approved, 92),
          (RequestStatus.paid, 91),
        ]),
      ),
      HelpRequest(
        id: 'rq-school',
        category: HelpCategory.school,
        status: RequestStatus.checking,
        createdAt: n.subtract(const Duration(days: 1, hours: 3)),
        amount: 6500,
        title: 'Olympic Primary School',
        reference: 'ADM-4471',
        timeline: steps([(RequestStatus.sent, 27), (RequestStatus.checking, 25)]),
      ),
      HelpRequest(
        id: 'rq-health',
        category: HelpCategory.health,
        status: RequestStatus.declined,
        createdAt: n.subtract(const Duration(days: 12)),
        amount: 18000,
        title: 'Mbagathi Hospital',
        reference: 'INV-20931',
        declineReason:
            'The bill was above the monthly limit for health and the photo was hard to read.',
        timeline: steps([
          (RequestStatus.sent, 290),
          (RequestStatus.checking, 288),
          (RequestStatus.declined, 270),
        ]),
      ),
    ];
  }

  @override
  Future<HelpRequest> submitRequest(RequestDraft d) async {
    _requireSession(Role.requester);
    await _wait(1.2);
    final limit = MockData.limits.firstWhere((l) => l.category == d.category);
    final amount = d.amount;
    if (d.category != HelpCategory.food &&
        (amount == null || amount < limit.minAmount || amount > limit.maxAmount)) {
      throw const ApiException(ApiErrorKind.invalid, 'That amount is outside your limits.');
    }
    final open = _allRequests.where((r) => r.category == d.category && r.status.isOpen);
    if (open.isNotEmpty) {
      throw ApiException(
        ApiErrorKind.rateLimited,
        'You already have an open ${d.category.label.toLowerCase()} request.',
      );
    }
    final r = HelpRequest(
      id: _id('rq'),
      category: d.category,
      status: RequestStatus.sent,
      createdAt: _now,
      amount: d.category == HelpCategory.food ? null : amount,
      title: switch (d.category) {
        HelpCategory.food => d.bundle?.label ?? 'Food bundle',
        HelpCategory.power => 'KPLC tokens',
        _ => d.institution,
      },
      reference: switch (d.category) {
        HelpCategory.food => d.locker?.name,
        HelpCategory.power => d.meter,
        _ => d.reference,
      },
      timeline: [TimelineStep(status: RequestStatus.sent, at: _now)],
    );
    _allRequests.insert(0, r);
    return r;
  }

  @override
  Future<List<HelpRequest>> listRequests() async {
    _requireSession(Role.requester);
    await _wait();
    return List.unmodifiable(_allRequests);
  }

  @override
  Future<HelpRequest> getRequest(String id) async {
    _requireSession(Role.requester);
    await _wait(0.6);
    return _allRequests.firstWhere(
      (r) => r.id == id,
      orElse: () => throw const ApiException(ApiErrorKind.notFound, 'Request not found.'),
    );
  }

  @override
  Future<List<Pickup>> listPickups() async {
    _requireSession(Role.requester);
    await _wait();
    _requests ??= _seedRequests();
    return List.unmodifiable(_pickups ?? const <Pickup>[]);
  }

  // ---------------- Shared ----------------

  @override
  Future<LedgerPage> getLedger({int limit = 50}) async {
    await _wait();
    final entries = MockData.ledger(_now).take(limit).toList();
    return LedgerPage(entryCount: 6241, chainOk: true, entries: entries);
  }

  @override
  Future<CircleWeek> getCircleWeek() async {
    await _wait(0.6);
    return MockData.week;
  }

  @override
  Future<List<AppNotification>> listNotifications() async {
    if (_token == null) throw const ApiException(ApiErrorKind.unauthorized);
    await _wait();
    final n = _now;
    final list = _isDonor
        ? [
            AppNotification(
              id: 'n-d1',
              title: 'Your gift arrived',
              body: 'KSh 1,000 is now in the circle. Thank you.',
              createdAt: n.subtract(const Duration(days: 3)),
              kind: NotificationKind.payment,
            ),
            AppNotification(
              id: 'n-d2',
              title: 'Back to school is 70% there',
              body: '27 of 40 students have their fees covered.',
              createdAt: n.subtract(const Duration(days: 5)),
              kind: NotificationKind.circle,
            ),
            AppNotification(
              id: 'n-d3',
              title: 'Your pledge was matched',
              body: 'Clinic check-ups in Kawangware found a family.',
              createdAt: n.subtract(const Duration(days: 9)),
              kind: NotificationKind.request,
            ),
          ]
        : [
            AppNotification(
              id: 'n-r1',
              title: 'Your bundle is ready',
              body: 'Collect it at Chui Locker Kibera Drive within 2 days.',
              createdAt: n.subtract(const Duration(hours: 2)),
              kind: NotificationKind.pickup,
            ),
            AppNotification(
              id: 'n-r2',
              title: 'We are checking your request',
              body: 'School fees request. We will update you soon.',
              createdAt: n.subtract(const Duration(hours: 25)),
              kind: NotificationKind.request,
            ),
            AppNotification(
              id: 'n-r3',
              title: 'Your token is here',
              body: 'KSh 500 of power for your meter.',
              createdAt: n.subtract(const Duration(days: 4)),
              kind: NotificationKind.token,
            ),
          ];
    return [
      for (final x in list)
        AppNotification(
          id: x.id,
          title: x.title,
          body: x.body,
          createdAt: x.createdAt,
          kind: x.kind,
          read:
              _readNotifications.contains(x.id) ||
              x.createdAt.isBefore(n.subtract(const Duration(days: 4))),
        ),
    ];
  }

  @override
  Future<void> markAllNotificationsRead() async {
    await _wait(0.3);
    _readNotifications.addAll(['n-d1', 'n-d2', 'n-d3', 'n-r1', 'n-r2', 'n-r3']);
  }

  @override
  Future<List<Helpline>> listHelplines() async {
    await _wait(0.5);
    return MockData.helplines;
  }
}
