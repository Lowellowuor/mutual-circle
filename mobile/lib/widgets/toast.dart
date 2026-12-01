import 'dart:async';

import 'package:material_ui/material_ui.dart';

import '../app/app_state.dart';
import '../app/theme/colors.dart';
import '../core/api/api.dart';
import '../core/haptics.dart';
import 'glass.dart';

enum ToastKind { info, success, error }

OverlayEntry? _current;

/// Shows a glass toast at the top of the screen.
void showToast(BuildContext context, String message, {ToastKind kind = ToastKind.info}) {
  final overlay = Overlay.maybeOf(context, rootOverlay: true);
  if (overlay == null) return;
  _current?.remove();
  late OverlayEntry entry;
  entry = OverlayEntry(
    builder: (_) => _Toast(
      message: message,
      kind: kind,
      onGone: () {
        if (_current == entry) _current = null;
        if (entry.mounted) entry.remove();
      },
    ),
  );
  _current = entry;
  overlay.insert(entry);
  if (kind == ToastKind.error) Haptic.error();
}

/// Shows an error from the data layer. An expired session goes back to sign-in.
void showError(BuildContext context, Object error) {
  if (error is ApiException && error.kind == ApiErrorKind.unauthorized && error.detail == null) {
    AppScope.read(context).sessionExpired();
    return;
  }
  showToast(context, errorText(error), kind: ToastKind.error);
}

class _Toast extends StatefulWidget {
  const _Toast({required this.message, required this.kind, required this.onGone});

  final String message;
  final ToastKind kind;
  final VoidCallback onGone;

  @override
  State<_Toast> createState() => _ToastState();
}

class _ToastState extends State<_Toast> with SingleTickerProviderStateMixin {
  late final _c = AnimationController(
    vsync: this,
    duration: const Duration(milliseconds: 380),
    reverseDuration: const Duration(milliseconds: 260),
  );
  late final _anim = CurvedAnimation(parent: _c, curve: Curves.easeOutCubic);
  Timer? _timer;

  @override
  void initState() {
    super.initState();
    _c.forward();
    _timer = Timer(const Duration(milliseconds: 2800), _hide);
  }

  Future<void> _hide() async {
    _timer?.cancel();
    if (!mounted) return;
    await _c.reverse();
    widget.onGone();
  }

  @override
  void dispose() {
    _timer?.cancel();
    _anim.dispose();
    _c.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final p = Palette.of(context);
    final (icon, color) = switch (widget.kind) {
      ToastKind.success => (Icons.check_circle_outline_rounded, AppColors.vivid),
      ToastKind.error => (Icons.error_outline_rounded, AppColors.danger),
      ToastKind.info => (Icons.info_outline_rounded, p.text),
    };
    final anim = _anim;
    return Positioned(
      left: 20,
      right: 20,
      top: MediaQuery.paddingOf(context).top + 12,
      child: SlideTransition(
        position: Tween(begin: const Offset(0, -1.2), end: Offset.zero).animate(anim),
        child: FadeTransition(
          opacity: anim,
          child: GestureDetector(
            onTap: _hide,
            onVerticalDragEnd: (_) => _hide(),
            child: Semantics(
              liveRegion: true,
              child: Glass(
                radius: 24,
                tint: p.isDark ? const Color(0xE6122218) : Colors.white.withValues(alpha: 0.82),
                padding: const EdgeInsets.symmetric(horizontal: 18, vertical: 14),
                child: Row(
                  children: [
                    Icon(icon, color: color, size: 22),
                    const SizedBox(width: 12),
                    Expanded(
                      child: Text(
                        widget.message,
                        style: Theme.of(context).textTheme.titleSmall,
                        maxLines: 3,
                      ),
                    ),
                  ],
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }
}
