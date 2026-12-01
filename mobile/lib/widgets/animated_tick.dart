import 'package:material_ui/material_ui.dart';

import '../app/theme/colors.dart';

/// A tick that draws itself.
class AnimatedTick extends StatelessWidget {
  const AnimatedTick({
    super.key,
    this.size = 28,
    this.color = AppColors.ink,
    this.strokeWidth = 3,
    this.duration = const Duration(milliseconds: 420),
    this.delay = Duration.zero,
  });

  final double size;
  final Color color;
  final double strokeWidth;
  final Duration duration;
  final Duration delay;

  @override
  Widget build(BuildContext context) {
    final total = duration + delay;
    final start = total.inMicroseconds == 0 ? 0.0 : delay.inMicroseconds / total.inMicroseconds;
    return TweenAnimationBuilder<double>(
      tween: Tween(begin: 0, end: 1),
      duration: total,
      curve: Interval(start, 1, curve: Curves.easeOutCubic),
      builder: (_, t, _) => CustomPaint(
        size: Size.square(size),
        painter: TickPainter(progress: t, color: color, strokeWidth: strokeWidth),
      ),
    );
  }
}

class TickPainter extends CustomPainter {
  TickPainter({required this.progress, required this.color, required this.strokeWidth});

  final double progress;
  final Color color;
  final double strokeWidth;

  @override
  void paint(Canvas canvas, Size size) {
    final path = Path()
      ..moveTo(size.width * 0.2, size.height * 0.53)
      ..lineTo(size.width * 0.42, size.height * 0.74)
      ..lineTo(size.width * 0.82, size.height * 0.3);
    final paint = Paint()
      ..color = color
      ..style = PaintingStyle.stroke
      ..strokeWidth = strokeWidth
      ..strokeCap = StrokeCap.round
      ..strokeJoin = StrokeJoin.round;
    for (final m in path.computeMetrics()) {
      canvas.drawPath(m.extractPath(0, m.length * progress), paint);
    }
  }

  @override
  bool shouldRepaint(TickPainter old) =>
      old.progress != progress || old.color != color || old.strokeWidth != strokeWidth;
}

/// Big success mark: a green disc that pops in, then the tick draws.
class SuccessMark extends StatelessWidget {
  const SuccessMark({super.key, this.size = 120});

  final double size;

  @override
  Widget build(BuildContext context) {
    return TweenAnimationBuilder<double>(
      tween: Tween(begin: 0, end: 1),
      duration: const Duration(milliseconds: 520),
      curve: Curves.easeOutBack,
      builder: (_, t, child) => Transform.scale(scale: t, child: child),
      child: Container(
        width: size,
        height: size,
        decoration: BoxDecoration(
          shape: BoxShape.circle,
          color: AppColors.accent,
          boxShadow: [
            BoxShadow(
              color: AppColors.accent.withValues(alpha: 0.45),
              blurRadius: 40,
              spreadRadius: 2,
            ),
          ],
        ),
        child: Center(
          child: AnimatedTick(
            size: size * 0.55,
            strokeWidth: size * 0.07,
            delay: const Duration(milliseconds: 300),
            duration: const Duration(milliseconds: 450),
          ),
        ),
      ),
    );
  }
}
