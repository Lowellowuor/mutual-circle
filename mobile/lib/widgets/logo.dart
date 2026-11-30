import 'package:material_ui/material_ui.dart';

import '../app/theme/colors.dart';
import 'glass.dart';

/// Mutual Circle mark: two overlapping circles inside a glass circle.
class CircleLogo extends StatelessWidget {
  const CircleLogo({super.key, this.size = 96});

  final double size;

  @override
  Widget build(BuildContext context) {
    final p = Palette.of(context);
    return Semantics(
      label: 'Mutual Circle',
      image: true,
      child: SizedBox.square(
        dimension: size,
        child: Glass(
          radius: size / 2,
          child: CustomPaint(
            painter: _RingsPainter(ink: p.isDark ? AppColors.darkText : AppColors.ink),
          ),
        ),
      ),
    );
  }
}

class _RingsPainter extends CustomPainter {
  _RingsPainter({required this.ink});

  final Color ink;

  @override
  void paint(Canvas canvas, Size s) {
    final r = s.width * 0.215;
    final cy = s.height / 2;
    final left = Offset(s.width / 2 - r * 0.57, cy);
    final right = Offset(s.width / 2 + r * 0.57, cy);
    final stroke = Paint()
      ..color = ink
      ..style = PaintingStyle.stroke
      ..strokeWidth = s.width * 0.04;
    canvas.drawCircle(left, r, Paint()..color = AppColors.accent);
    canvas.drawCircle(right, r, Paint()..color = AppColors.leaf.withValues(alpha: 0.7));
    canvas.drawCircle(right, r, stroke);
    canvas.drawCircle(left, r, stroke);
  }

  @override
  bool shouldRepaint(_RingsPainter old) => old.ink != ink;
}
