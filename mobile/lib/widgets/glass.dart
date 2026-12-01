import 'dart:ui' show ImageFilter;

import 'package:material_ui/material_ui.dart';

import '../app/theme/colors.dart';
import 'pressable.dart';

/// Frosted glass surface: translucent white, background blur, 1px border
/// and a soft green shadow.
class Glass extends StatelessWidget {
  const Glass({
    super.key,
    required this.child,
    this.radius = 28,
    this.padding = EdgeInsets.zero,
    this.blur = 28,
    this.tint,
    this.shadow = true,
    this.borderRadius,
  });

  final Widget child;
  final double radius;
  final EdgeInsetsGeometry padding;
  final double blur;
  final Color? tint;
  final bool shadow;
  final BorderRadius? borderRadius;

  @override
  Widget build(BuildContext context) {
    final p = Palette.of(context);
    final br = borderRadius ?? BorderRadius.circular(radius);
    return DecoratedBox(
      decoration: BoxDecoration(
        borderRadius: br,
        boxShadow: shadow
            ? [
                BoxShadow(
                  color: p.shadow,
                  blurRadius: 30,
                  offset: const Offset(0, 12),
                  spreadRadius: -6,
                ),
              ]
            : null,
      ),
      child: ClipRRect(
        borderRadius: br,
        child: BackdropFilter(
          filter: ImageFilter.blur(sigmaX: blur, sigmaY: blur),
          child: DecoratedBox(
            decoration: BoxDecoration(
              color: tint ?? p.glassFill,
              borderRadius: br,
              border: Border.all(color: p.glassBorder),
            ),
            child: Padding(padding: padding, child: child),
          ),
        ),
      ),
    );
  }
}

/// A tappable glass card with the standard padding.
class GlassCard extends StatelessWidget {
  const GlassCard({
    super.key,
    required this.child,
    this.onTap,
    this.padding = const EdgeInsets.all(20),
    this.radius = 28,
    this.tint,
  });

  final Widget child;
  final VoidCallback? onTap;
  final EdgeInsetsGeometry padding;
  final double radius;
  final Color? tint;

  @override
  Widget build(BuildContext context) {
    final card = Glass(radius: radius, padding: padding, tint: tint, child: child);
    if (onTap == null) return card;
    return Pressable(onTap: onTap, child: card);
  }
}

/// Round glass button for icons (back, close, bell).
class GlassIconButton extends StatelessWidget {
  const GlassIconButton({
    super.key,
    required this.icon,
    required this.onTap,
    this.size = 44,
    this.semanticLabel,
    this.badge = false,
  });

  final IconData icon;
  final VoidCallback? onTap;
  final double size;
  final String? semanticLabel;
  final bool badge;

  @override
  Widget build(BuildContext context) {
    final p = Palette.of(context);
    return Semantics(
      button: true,
      label: semanticLabel,
      child: Pressable(
        onTap: onTap,
        child: SizedBox.square(
          dimension: size,
          child: Stack(
            children: [
              Glass(
                radius: size / 2,
                shadow: false,
                child: Center(
                  child: Icon(icon, size: size * 0.5, color: p.text),
                ),
              ),
              if (badge)
                Positioned(
                  right: size * 0.2,
                  top: size * 0.2,
                  child: Container(
                    width: 9,
                    height: 9,
                    decoration: BoxDecoration(
                      color: AppColors.vivid,
                      shape: BoxShape.circle,
                      border: Border.all(color: p.background, width: 1.5),
                    ),
                  ),
                ),
            ],
          ),
        ),
      ),
    );
  }
}

/// Coloured round icon holder used in tiles and stats.
class IconBubble extends StatelessWidget {
  const IconBubble(this.icon, {super.key, this.size = 44, this.color, this.iconColor});

  final IconData icon;
  final double size;
  final Color? color;
  final Color? iconColor;

  @override
  Widget build(BuildContext context) {
    final p = Palette.of(context);
    return Container(
      width: size,
      height: size,
      decoration: BoxDecoration(
        shape: BoxShape.circle,
        color: color ?? (p.isDark ? AppColors.accent.withValues(alpha: 0.16) : AppColors.mint),
      ),
      child: Icon(
        icon,
        size: size * 0.5,
        color: iconColor ?? (p.isDark ? AppColors.fresh : AppColors.ink),
      ),
    );
  }
}
