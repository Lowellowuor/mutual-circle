import 'package:material_ui/material_ui.dart';

/// Page transition used everywhere: slide + fade (350 ms, easeOutCubic),
/// with an iPhone-style swipe from the left edge to go back.
class AppRoute<T> extends PageRoute<T> {
  AppRoute({required this.builder, super.settings, super.fullscreenDialog});

  final WidgetBuilder builder;

  @override
  Color? get barrierColor => null;

  @override
  String? get barrierLabel => null;

  @override
  bool get maintainState => true;

  @override
  Duration get transitionDuration => const Duration(milliseconds: 350);

  @override
  Duration get reverseTransitionDuration => const Duration(milliseconds: 320);

  @override
  Widget buildPage(
    BuildContext context,
    Animation<double> animation,
    Animation<double> secondary,
  ) => builder(context);

  bool get _canSwipeBack =>
      !isFirst &&
      !fullscreenDialog &&
      isActive &&
      popDisposition == RoutePopDisposition.pop &&
      !(navigator?.userGestureInProgress ?? false);

  @override
  Widget buildTransitions(
    BuildContext context,
    Animation<double> animation,
    Animation<double> secondaryAnimation,
    Widget child,
  ) {
    final linear = navigator?.userGestureInProgress ?? false;
    final curve = linear ? Curves.linear : Curves.easeOutCubic;
    final inSlide = animation.drive(
      Tween(
        begin: fullscreenDialog
            ? const Offset(0, 0.12)
            : (linear ? const Offset(1, 0) : const Offset(0.35, 0)),
        end: Offset.zero,
      ).chain(CurveTween(curve: curve)),
    );
    final inFade = linear
        ? kAlwaysCompleteAnimation
        : animation.drive(CurveTween(curve: const Interval(0, 0.7, curve: Curves.easeOut)));
    final outSlide = secondaryAnimation.drive(
      Tween(begin: Offset.zero, end: const Offset(-0.12, 0)).chain(CurveTween(curve: curve)),
    );
    return SlideTransition(
      position: outSlide,
      child: FadeTransition(
        opacity: inFade,
        child: SlideTransition(
          position: inSlide,
          child: _BackSwipe(
            enabled: () => _canSwipeBack,
            onStart: () => navigator!.didStartUserGesture(),
            onUpdate: (delta) => controller!.value -= delta,
            onEnd: _endSwipe,
            child: child,
          ),
        ),
      ),
    );
  }

  void _endSwipe(double velocity) {
    final c = controller!;
    final nav = navigator!;
    final goBack = velocity.abs() >= 1.0 ? velocity > 0 : c.value < 0.6;
    if (goBack) {
      nav.pop();
      if (c.isAnimating) {
        c.animateBack(0, duration: const Duration(milliseconds: 260), curve: Curves.easeOutCubic);
      }
    } else {
      c.animateTo(1, duration: const Duration(milliseconds: 260), curve: Curves.easeOutCubic);
    }
    if (c.isAnimating) {
      late AnimationStatusListener l;
      l = (_) {
        nav.didStopUserGesture();
        c.removeStatusListener(l);
      };
      c.addStatusListener(l);
    } else {
      nav.didStopUserGesture();
    }
  }
}

class _BackSwipe extends StatefulWidget {
  const _BackSwipe({
    required this.enabled,
    required this.onStart,
    required this.onUpdate,
    required this.onEnd,
    required this.child,
  });

  final bool Function() enabled;
  final VoidCallback onStart;

  /// Fraction of screen width moved.
  final ValueChanged<double> onUpdate;

  /// Velocity in screen widths per second.
  final ValueChanged<double> onEnd;
  final Widget child;

  @override
  State<_BackSwipe> createState() => _BackSwipeState();
}

class _BackSwipeState extends State<_BackSwipe> {
  bool _active = false;

  double get _width => context.size?.width ?? 1;

  @override
  Widget build(BuildContext context) {
    return Stack(
      fit: StackFit.passthrough,
      children: [
        widget.child,
        Positioned(
          left: 0,
          top: 0,
          bottom: 0,
          width: 22,
          child: GestureDetector(
            behavior: HitTestBehavior.translucent,
            onHorizontalDragStart: (_) {
              if (!widget.enabled()) return;
              _active = true;
              widget.onStart();
            },
            onHorizontalDragUpdate: (d) {
              if (_active) widget.onUpdate((d.primaryDelta ?? 0) / _width);
            },
            onHorizontalDragEnd: (d) {
              if (!_active) return;
              _active = false;
              widget.onEnd(d.velocity.pixelsPerSecond.dx / _width);
            },
            onHorizontalDragCancel: () {
              if (!_active) return;
              _active = false;
              widget.onEnd(0);
            },
          ),
        ),
      ],
    );
  }
}

/// Short navigation helpers.
extension Nav on BuildContext {
  Future<T?> push<T>(Widget page, {bool modal = false}) =>
      Navigator.of(this).push<T>(AppRoute<T>(builder: (_) => page, fullscreenDialog: modal));

  Future<T?> replaceWith<T>(Widget page) =>
      Navigator.of(this).pushReplacement<T, Object?>(AppRoute<T>(builder: (_) => page));

  /// Clears the stack and shows [page].
  Future<T?> resetTo<T>(Widget page) =>
      Navigator.of(this).pushAndRemoveUntil<T>(AppRoute<T>(builder: (_) => page), (_) => false);

  void back<T>([T? result]) => Navigator.of(this).pop<T>(result);

  /// Pops back to the first screen of the stack (a tab shell).
  void backToRoot() => Navigator.of(this).popUntil((r) => r.isFirst);
}
