import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';

import 'colors.dart';

const _font = 'Poppins';

abstract final class AppTheme {
  static ThemeData light() => _build(Brightness.light);
  static ThemeData dark() => _build(Brightness.dark);

  static ThemeData _build(Brightness b) {
    final dark = b == Brightness.dark;
    final p = dark ? Palette.dark : Palette.light;
    final scheme = ColorScheme(
      brightness: b,
      primary: AppColors.accent,
      onPrimary: AppColors.ink,
      secondary: AppColors.fresh,
      onSecondary: AppColors.ink,
      error: AppColors.danger,
      onError: Colors.white,
      surface: p.background,
      onSurface: p.text,
    );
    final text = _textTheme(p.text, p.muted);
    return ThemeData(
      useMaterial3: true,
      brightness: b,
      colorScheme: scheme,
      fontFamily: _font,
      scaffoldBackgroundColor: p.background,
      textTheme: text,
      splashFactory: NoSplash.splashFactory,
      highlightColor: Colors.transparent,
      splashColor: Colors.transparent,
      textSelectionTheme: TextSelectionThemeData(
        cursorColor: AppColors.accent,
        selectionColor: AppColors.accent.withValues(alpha: 0.35),
        selectionHandleColor: AppColors.accent,
      ),
      progressIndicatorTheme: const ProgressIndicatorThemeData(color: AppColors.accent),
      iconTheme: IconThemeData(color: p.text),
      dividerColor: p.glassBorder,
      appBarTheme: AppBarTheme(
        systemOverlayStyle: dark
            ? SystemUiOverlayStyle.light.copyWith(
                statusBarColor: Colors.transparent,
                systemNavigationBarColor: Colors.transparent,
              )
            : SystemUiOverlayStyle.dark.copyWith(
                statusBarColor: Colors.transparent,
                systemNavigationBarColor: Colors.transparent,
              ),
      ),
    );
  }

  static TextTheme _textTheme(Color ink, Color muted) {
    TextStyle s(double size, FontWeight w, {double ls = 0, double h = 1.3, Color? c}) => TextStyle(
      fontFamily: _font,
      fontSize: size,
      fontWeight: w,
      letterSpacing: ls,
      height: h,
      color: c ?? ink,
    );
    return TextTheme(
      displayLarge: s(46, FontWeight.w600, ls: -1.8, h: 1.05),
      displayMedium: s(40, FontWeight.w600, ls: -1.5, h: 1.08),
      displaySmall: s(36, FontWeight.w600, ls: -1.2, h: 1.1),
      headlineMedium: s(28, FontWeight.w600, ls: -0.8, h: 1.15),
      headlineSmall: s(22, FontWeight.w600, ls: -0.5, h: 1.2),
      titleLarge: s(18, FontWeight.w600, ls: -0.2),
      titleMedium: s(16, FontWeight.w600, ls: -0.1),
      titleSmall: s(14, FontWeight.w600),
      bodyLarge: s(16, FontWeight.w400, h: 1.45),
      bodyMedium: s(14, FontWeight.w400, h: 1.45, c: muted),
      bodySmall: s(12, FontWeight.w400, h: 1.4, c: muted),
      labelLarge: s(16, FontWeight.w600, ls: -0.1),
      labelMedium: s(13, FontWeight.w500),
      labelSmall: s(11, FontWeight.w500, ls: 0.3, c: muted),
    );
  }
}

/// Shortcut to the theme's text styles.
extension TextX on BuildContext {
  TextTheme get text => Theme.of(this).textTheme;
  Palette get palette => Palette.of(this);
}
