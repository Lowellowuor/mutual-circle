import 'package:material_ui/material_ui.dart';

/// Brand palette. Names follow the approved concept.
abstract final class AppColors {
  static const mint = Color(0xFFE3F9E3);
  static const leaf = Color(0xFFA0EBA0);
  static const fresh = Color(0xFF66EC66);
  static const accent = Color(0xFF2DE62D);
  static const vivid = Color(0xFF00DD00);

  static const ink = Color(0xFF0B1F0F);
  static const muted = Color(0xFF44604A);
  static const background = Color(0xFFEAF8EA);

  static const darkBackground = Color(0xFF06110A);
  static const darkText = Color(0xFFEAFBEA);
  static const darkMuted = Color(0xFFA9C4AF);

  static const danger = Color(0xFFE5484D);
  static const warning = Color(0xFFF5A524);
}

/// Colours that change with brightness. Read with `Palette.of(context)`.
@immutable
class Palette {
  const Palette._({
    required this.isDark,
    required this.background,
    required this.text,
    required this.muted,
    required this.glassFill,
    required this.glassBorder,
    required this.shadow,
    required this.blobA,
    required this.blobB,
    required this.blobC,
  });

  final bool isDark;
  final Color background;
  final Color text;
  final Color muted;
  final Color glassFill;
  final Color glassBorder;
  final Color shadow;
  final Color blobA;
  final Color blobB;
  final Color blobC;

  static final light = Palette._(
    isDark: false,
    background: AppColors.background,
    text: AppColors.ink,
    muted: AppColors.muted,
    glassFill: Colors.white.withValues(alpha: 0.55),
    glassBorder: Colors.white.withValues(alpha: 0.85),
    shadow: AppColors.vivid.withValues(alpha: 0.12),
    blobA: AppColors.fresh.withValues(alpha: 0.55),
    blobB: AppColors.leaf.withValues(alpha: 0.75),
    blobC: AppColors.accent.withValues(alpha: 0.35),
  );

  static final dark = Palette._(
    isDark: true,
    background: AppColors.darkBackground,
    text: AppColors.darkText,
    muted: AppColors.darkMuted,
    glassFill: Colors.white.withValues(alpha: 0.08),
    glassBorder: Colors.white.withValues(alpha: 0.16),
    shadow: Colors.black.withValues(alpha: 0.35),
    blobA: AppColors.vivid.withValues(alpha: 0.30),
    blobB: AppColors.accent.withValues(alpha: 0.18),
    blobC: AppColors.fresh.withValues(alpha: 0.20),
  );

  static Palette of(BuildContext context) =>
      Theme.of(context).brightness == Brightness.dark ? dark : light;
}
