import 'package:material_ui/material_ui.dart';

import '../core/api/api.dart';
import '../core/models/account.dart';
import '../core/storage/prefs.dart';
import '../core/storage/session_store.dart';

/// App-wide state: session, profile, appearance and settings.
class AppState extends ChangeNotifier {
  AppState({required this.api, required this.sessions, required this.prefs})
    : _themeMode = prefs.themeMode,
      _notificationsOn = prefs.notificationsOn;

  final Api api;
  final SessionStore sessions;
  final Prefs prefs;

  /// Set by the app shell; shows sign-in when the session expires.
  VoidCallback? onSessionExpired;

  Session? _session;
  DonorProfile? _donor;
  RequesterProfile? _requester;
  ThemeMode _themeMode;
  bool _notificationsOn;
  int _unread = 0;
  bool _expiring = false;

  Session? get session => _session;
  Role? get role => _session?.role;
  bool get signedIn => _session != null;
  DonorProfile? get donor => _donor;
  RequesterProfile? get requester => _requester;
  ThemeMode get themeMode => _themeMode;
  bool get notificationsOn => _notificationsOn;
  bool get introSeen => prefs.introSeen;
  int get unread => _unread;

  String get nickname => _donor?.nickname ?? _requester?.nickname ?? '';

  /// Loads a saved session on start. Returns the role, or null.
  Future<Role?> restore() async {
    final s = await sessions.read();
    if (s == null) return null;
    _session = s;
    api.useSession(s);
    try {
      await refreshProfile();
    } on ApiException catch (e) {
      if (e.kind == ApiErrorKind.unauthorized) {
        await _clear();
        return null;
      }
      // Offline: keep the session and carry on; screens retry.
    }
    return _session?.role;
  }

  Future<void> signIn(Session s) async {
    _expiring = false;
    _session = s;
    api.useSession(s);
    await sessions.write(s);
    try {
      await refreshProfile();
    } on ApiException catch (e) {
      if (e.kind == ApiErrorKind.unauthorized) rethrow;
    }
    notifyListeners();
  }

  Future<void> refreshProfile() async {
    switch (_session?.role) {
      case Role.donor:
        _donor = await api.getDonorProfile();
      case Role.requester:
        _requester = await api.getRequesterProfile();
      case null:
        return;
    }
    notifyListeners();
  }

  void setDonor(DonorProfile p) {
    _donor = p;
    notifyListeners();
  }

  void setRequester(RequesterProfile p) {
    _requester = p;
    notifyListeners();
  }

  void setUnread(int n) {
    if (n == _unread) return;
    _unread = n;
    notifyListeners();
  }

  Future<void> signOut() async {
    await api.signOut();
    await _clear();
  }

  Future<void> deleteAccount() async {
    await api.deleteAccount();
    await _clear();
  }

  /// Called by the data layer when the backend rejects the session.
  void sessionExpired() {
    if (_expiring || _session == null) return;
    _expiring = true;
    _clear().then((_) => onSessionExpired?.call());
  }

  Future<void> _clear() async {
    _session = null;
    _donor = null;
    _requester = null;
    _unread = 0;
    api.useSession(null);
    await sessions.clear();
    notifyListeners();
  }

  Future<void> setThemeMode(ThemeMode m) async {
    _themeMode = m;
    notifyListeners();
    await prefs.setThemeMode(m);
  }

  Future<void> setNotificationsOn(bool v) async {
    _notificationsOn = v;
    notifyListeners();
    await prefs.setNotificationsOn(v);
  }

  Future<void> markIntroSeen() => prefs.setIntroSeen();
}

/// Makes [AppState] available below it. `AppScope.of(context)` rebuilds on
/// change; `AppScope.read(context)` does not.
class AppScope extends InheritedNotifier<AppState> {
  const AppScope({super.key, required AppState state, required super.child})
    : super(notifier: state);

  static AppState of(BuildContext context) =>
      context.dependOnInheritedWidgetOfExactType<AppScope>()!.notifier!;

  static AppState read(BuildContext context) =>
      context.getInheritedWidgetOfExactType<AppScope>()!.notifier!;
}

extension AppStateX on BuildContext {
  AppState get app => AppScope.read(this);
  Api get api => AppScope.read(this).api;
}
