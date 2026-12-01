import 'package:material_ui/material_ui.dart';

import '../app/theme/colors.dart';
import '../core/haptics.dart';
import 'animated_tick.dart';
import 'glass.dart';
import 'pressable.dart';
import 'toast.dart';

enum ButtonTone {
  /// #2DE62D pill with dark text. The one main action on a screen.
  primary,

  /// Glass pill.
  secondary,

  /// Solid ink pill for the final confirm step.
  confirm,
}

enum _Phase { idle, loading, success }

/// Pill button, 64 high. Icon sits left of the label, both centred.
///
/// Use [onTap] for plain actions. Use [onAsync] for actions that talk to
/// the backend: the pill shrinks to a circle with a spinner, then shows a
/// tick when [onAsync] returns true, then calls [onDone]. Errors show a
/// toast and the button returns to idle. [validate] runs first; if it
/// returns false the button shakes instead.
class AppButton extends StatefulWidget {
  const AppButton({
    super.key,
    required this.label,
    this.icon,
    this.onTap,
    this.onAsync,
    this.onDone,
    this.validate,
    this.tone = ButtonTone.primary,
    this.expand = true,
    this.height = 64,
    this.showSuccess = true,
  });

  const AppButton.secondary({
    super.key,
    required this.label,
    this.icon,
    this.onTap,
    this.onAsync,
    this.onDone,
    this.validate,
    this.expand = true,
    this.height = 64,
    this.showSuccess = false,
  }) : tone = ButtonTone.secondary;

  const AppButton.confirm({
    super.key,
    required this.label,
    this.icon,
    this.onTap,
    this.onAsync,
    this.onDone,
    this.validate,
    this.expand = true,
    this.height = 64,
    this.showSuccess = true,
  }) : tone = ButtonTone.confirm;

  final String label;
  final IconData? icon;
  final VoidCallback? onTap;
  final Future<bool> Function()? onAsync;
  final VoidCallback? onDone;
  final bool Function()? validate;
  final ButtonTone tone;
  final bool expand;
  final double height;
  final bool showSuccess;

  @override
  State<AppButton> createState() => _AppButtonState();
}

class _AppButtonState extends State<AppButton> with SingleTickerProviderStateMixin {
  _Phase _phase = _Phase.idle;
  late final _shake = AnimationController(vsync: this, duration: const Duration(milliseconds: 420));

  bool get _enabled => widget.onTap != null || widget.onAsync != null;

  @override
  void dispose() {
    _shake.dispose();
    super.dispose();
  }

  Future<void> _press() async {
    if (_phase != _Phase.idle) return;
    if (widget.validate != null && !widget.validate!()) {
      Haptic.error();
      _shake.forward(from: 0).ignore();
      return;
    }
    if (widget.onAsync == null) {
      widget.onTap?.call();
      return;
    }
    setState(() => _phase = _Phase.loading);
    try {
      final ok = await widget.onAsync!();
      if (!mounted) return;
      if (!ok) {
        setState(() => _phase = _Phase.idle);
        return;
      }
      if (widget.showSuccess) {
        Haptic.success();
        setState(() => _phase = _Phase.success);
        await Future<void>.delayed(const Duration(milliseconds: 750));
        if (!mounted) return;
      }
      widget.onDone?.call();
      await Future<void>.delayed(const Duration(milliseconds: 400));
      if (mounted) setState(() => _phase = _Phase.idle);
    } catch (e) {
      if (!mounted) return;
      setState(() => _phase = _Phase.idle);
      showError(context, e);
    }
  }

  @override
  Widget build(BuildContext context) {
    final p = Palette.of(context);
    final (bg, fg) = switch (widget.tone) {
      ButtonTone.primary => (AppColors.accent, AppColors.ink),
      ButtonTone.secondary => (Colors.transparent, p.text),
      ButtonTone.confirm => (
        p.isDark ? AppColors.darkText : AppColors.ink,
        p.isDark ? AppColors.ink : Colors.white,
      ),
    };
    final h = widget.height;
    final busy = _phase != _Phase.idle;

    Widget content = switch (_phase) {
      _Phase.loading => SizedBox.square(
        key: const ValueKey('l'),
        dimension: 24,
        child: CircularProgressIndicator(strokeWidth: 2.6, color: fg, strokeCap: StrokeCap.round),
      ),
      _Phase.success => AnimatedTick(key: const ValueKey('s'), size: 30, color: fg),
      _Phase.idle => Row(
        key: const ValueKey('i'),
        mainAxisSize: MainAxisSize.min,
        children: [
          if (widget.icon != null) ...[
            Icon(widget.icon, color: fg, size: 22),
            const SizedBox(width: 10),
          ],
          Flexible(
            child: Text(
              widget.label,
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              style: Theme.of(context).textTheme.labelLarge?.copyWith(color: fg),
            ),
          ),
        ],
      ),
    };
    content = AnimatedSwitcher(
      duration: const Duration(milliseconds: 220),
      transitionBuilder: (c, a) => FadeTransition(
        opacity: a,
        child: ScaleTransition(scale: Tween(begin: 0.8, end: 1.0).animate(a), child: c),
      ),
      child: content,
    );

    final pill = LayoutBuilder(
      builder: (context, c) {
        final full = widget.expand && c.hasBoundedWidth ? c.maxWidth : null;
        final width = busy ? h : full;
        final inner = AnimatedContainer(
          duration: const Duration(milliseconds: 380),
          curve: Curves.easeOutCubic,
          height: h,
          width: width,
          padding: busy ? EdgeInsets.zero : const EdgeInsets.symmetric(horizontal: 24),
          alignment: Alignment.center,
          decoration: widget.tone == ButtonTone.secondary
              ? null
              : BoxDecoration(
                  color: bg,
                  borderRadius: BorderRadius.circular(h / 2),
                  boxShadow: widget.tone == ButtonTone.primary && _enabled
                      ? [
                          BoxShadow(
                            color: AppColors.accent.withValues(alpha: p.isDark ? 0.25 : 0.4),
                            blurRadius: 24,
                            offset: const Offset(0, 10),
                            spreadRadius: -6,
                          ),
                        ]
                      : null,
                ),
          child: content,
        );
        final body = widget.tone == ButtonTone.secondary
            ? Glass(radius: h / 2, shadow: false, child: inner)
            : inner;
        return Center(widthFactor: widget.expand ? null : 1, heightFactor: 1, child: body);
      },
    );

    return Semantics(
      button: true,
      enabled: _enabled,
      label: widget.label,
      excludeSemantics: true,
      child: AnimatedBuilder(
        animation: _shake,
        builder: (_, child) {
          final t = _shake.value;
          final dx = t == 0 ? 0.0 : 10 * (1 - t) * _wave(t);
          return Transform.translate(offset: Offset(dx, 0), child: child);
        },
        child: Pressable(
          onTap: _enabled && !busy ? _press : (busy ? () {} : null),
          haptic: !busy,
          scale: busy ? 1 : 0.96,
          child: pill,
        ),
      ),
    );
  }

  static double _wave(double t) {
    // Three quick side-to-side swings.
    final x = t * 6;
    final f = x - x.floorToDouble();
    final v = f < 0.5 ? f * 4 - 1 : 3 - f * 4;
    return v;
  }
}

/// Small text button for secondary links ("Resend code", "Not now").
class LinkButton extends StatelessWidget {
  const LinkButton({super.key, required this.label, this.onTap, this.icon});

  final String label;
  final VoidCallback? onTap;
  final IconData? icon;

  @override
  Widget build(BuildContext context) {
    final p = Palette.of(context);
    final style = Theme.of(context).textTheme.titleSmall?.copyWith(
      color: onTap == null ? p.muted : (p.isDark ? AppColors.fresh : AppColors.ink),
      decoration: TextDecoration.underline,
      decorationColor: AppColors.accent,
      decorationThickness: 2,
    );
    return Pressable(
      onTap: onTap,
      child: Padding(
        padding: const EdgeInsets.symmetric(vertical: 10, horizontal: 8),
        child: Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            if (icon != null) ...[
              Icon(icon, size: 18, color: style?.color),
              const SizedBox(width: 6),
            ],
            Text(label, style: style),
          ],
        ),
      ),
    );
  }
}
