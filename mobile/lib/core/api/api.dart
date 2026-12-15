import '../models/account.dart';
import '../models/category.dart';
import '../models/giving.dart';
import '../models/help_request.dart';
import '../models/stats.dart';

export 'api_exception.dart';

/// Everything the app asks of the backend. Implemented by `MockApi`
/// (sample data) and `HttpApi` (real backend). Every method may throw
/// `ApiException`.
abstract interface class Api {
  /// True when running on sample data.
  bool get isDemo;

  /// Called by the app with the stored session (or null when signed out).
  void useSession(Session? session);

  // ---------------- Auth: donor ----------------

  /// Texts a 6-digit sign-in code to +254[phone] (9 local digits).
  Future<void> donorStartPhone({required String nickname, required String phone});

  /// Checks the SMS code and returns the donor session.
  Future<Session> donorVerifyPhone({required String phone, required String code});

  /// Sends a 6-digit code to [email]. Demo only until the backend has email sign-in.
  Future<void> donorStartEmail({required String nickname, required String email});

  Future<Session> donorVerifyEmail({required String email, required String code});

  /// Starts Google sign-in. The app opens the returned URL in an in-app browser.
  /// Demo only until the backend has Google sign-in.
  Future<GoogleSignInStart> donorGoogleStart();

  /// Called when the browser closes. Returns null if sign-in did not finish.
  Future<GoogleSignInResult?> donorGoogleFinish(String state);

  Future<DonorProfile> donorSetNickname(String nickname);

  // ---------------- Auth: requester ----------------

  /// Sends a 6-digit SMS code to +254[phone].
  Future<void> requesterStartPhone({required String nickname, required String phone});

  Future<Session> requesterVerifyPhone({required String phone, required String code});

  Future<RequesterProfile> requesterSetNickname(String nickname);

  /// Texts a code to the new number, +254[phone].
  Future<void> requesterChangePhoneStart(String phone);

  Future<RequesterProfile> requesterChangePhoneVerify({
    required String phone,
    required String code,
  });

  // ---------------- Account ----------------

  /// Revokes the session on the backend. Never throws.
  Future<void> signOut();

  /// Deletes the account and its personal data. Refused with a conflict while
  /// a request is in progress.
  Future<void> deleteAccount();

  // ---------------- Donor ----------------

  Future<DonorProfile> getDonorProfile();

  Future<DonorProfile> setShowOnLedger(bool show);

  Future<DonorHome> getDonorHome();

  /// Creates a gift and returns the Paystack checkout to open.
  Future<CheckoutSession> startGift({
    required int amount,
    required GiveTarget target,
    required bool anonymous,
    required bool monthly,
  });

  /// Asks the backend to confirm the payment with Paystack.
  Future<PaymentResult> verifyPayment(String reference);

  Future<List<Receipt>> listReceipts();

  Future<MonthlyPlan?> getMonthlyPlan();

  Future<MonthlyPlan> updateMonthlyPlan({int? amount, bool? paused});

  Future<void> cancelMonthlyPlan();

  Future<List<Pledge>> listPledges();

  Future<Pledge> createPledge({
    required PledgeType type,
    required String description,
    required String locality,
    int? maxValue,
  });

  Future<List<Campaign>> listCampaigns();

  Future<Impact> getImpact();

  // ---------------- Requester ----------------

  Future<RequesterProfile> getRequesterProfile();

  Future<RequesterProfile> submitRegistration(Registration r);

  /// KSh the signed-in person has been helped with, over all their own paid
  /// or fulfilled requests.
  Future<int> getHelpedTotal();

  Future<List<CategoryLimit>> getLimits();

  Future<List<Locker>> listLockers();

  Future<HelpRequest> submitRequest(RequestDraft draft);

  Future<List<HelpRequest>> listRequests();

  Future<HelpRequest> getRequest(String id);

  Future<List<Pickup>> listPickups();

  // ---------------- Shared ----------------

  Future<LedgerPage> getLedger({int limit = 50});

  Future<CircleWeek> getCircleWeek();

  Future<List<AppNotification>> listNotifications();

  Future<void> markAllNotificationsRead();

  Future<List<Helpline>> listHelplines();
}
