import 'package:material_ui/material_ui.dart';
import 'package:shared_preferences/shared_preferences.dart';

/// Non-sensitive settings. Never store tokens, phone numbers or codes here.
class Prefs {
  Prefs(this._p);

  final SharedPreferences _p;

  static Future<Prefs> load() async => Prefs(await SharedPreferences.getInstance());

  static const _kTheme = 'theme_mode';
  static const _kIntro = 'intro_seen';
  static const _kNotify = 'notifications_on';

  ThemeMode get themeMode => switch (_p.getString(_kTheme)) {
    'light' => ThemeMode.light,
    'dark' => ThemeMode.dark,
    _ => ThemeMode.system,
  };

  Future<void> setThemeMode(ThemeMode m) => _p.setString(_kTheme, m.name);

  bool get introSeen => _p.getBool(_kIntro) ?? false;
  Future<void> setIntroSeen() => _p.setBool(_kIntro, true);

  bool get notificationsOn => _p.getBool(_kNotify) ?? true;
  Future<void> setNotificationsOn(bool v) => _p.setBool(_kNotify, v);
}
