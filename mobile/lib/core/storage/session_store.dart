import 'package:flutter_secure_storage/flutter_secure_storage.dart';

import '../models/account.dart';

/// Keeps the session token in the platform keystore / keychain.
abstract interface class SessionStore {
  Future<Session?> read();
  Future<void> write(Session session);
  Future<void> clear();
}

class SecureSessionStore implements SessionStore {
  SecureSessionStore([FlutterSecureStorage? storage])
    : _s =
          storage ??
          const FlutterSecureStorage(
            aOptions: AndroidOptions(),
            iOptions: IOSOptions(accessibility: KeychainAccessibility.first_unlock_this_device),
          );

  final FlutterSecureStorage _s;

  static const _kToken = 'mc.session.token';
  static const _kRole = 'mc.session.role';

  @override
  Future<Session?> read() async {
    try {
      final token = await _s.read(key: _kToken);
      final role = await _s.read(key: _kRole);
      if (token == null || token.isEmpty || role == null) return null;
      final r = Role.values.where((v) => v.name == role).firstOrNull;
      return r == null ? null : Session(token: token, role: r);
    } on Exception {
      // A corrupted keystore entry means the user signs in again.
      await clear();
      return null;
    }
  }

  @override
  Future<void> write(Session session) async {
    await _s.write(key: _kToken, value: session.token);
    await _s.write(key: _kRole, value: session.role.name);
  }

  @override
  Future<void> clear() async {
    try {
      await _s.delete(key: _kToken);
      await _s.delete(key: _kRole);
    } on Exception {
      // Nothing more we can do; the token is unusable anyway.
    }
  }
}

/// In-memory store for tests.
class MemorySessionStore implements SessionStore {
  Session? _session;

  @override
  Future<Session?> read() async => _session;

  @override
  Future<void> write(Session session) async => _session = session;

  @override
  Future<void> clear() async => _session = null;
}
