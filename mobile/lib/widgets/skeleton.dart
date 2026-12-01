import 'package:material_ui/material_ui.dart';

import '../app/theme/colors.dart';
import 'glass.dart';

/// Shimmer that sweeps across every [SkeletonBox] below it.
class Shimmer extends StatefulWidget {
  const Shimmer({super.key, required this.child});

  final Widget child;

  @override
  State<Shimmer> createState() => _ShimmerState();
}

class _ShimmerState extends State<Shimmer> with SingleTickerProviderStateMixin {
  late final _c = AnimationController(vsync: this, duration: const Duration(milliseconds: 1400))
    ..repeat();

  @override
  void dispose() {
    _c.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final p = Palette.of(context);
    final base = p.isDark
        ? Colors.white.withValues(alpha: 0.07)
        : AppColors.ink.withValues(alpha: 0.06);
    final hi = p.isDark
        ? Colors.white.withValues(alpha: 0.16)
        : Colors.white.withValues(alpha: 0.9);
    return Semantics(
      label: 'Loading',
      child: AnimatedBuilder(
        animation: _c,
        builder: (_, child) => ShaderMask(
          blendMode: BlendMode.srcATop,
          shaderCallback: (rect) {
            final dx = rect.width * (_c.value * 2.5 - 1.25);
            return LinearGradient(
              colors: [base, hi, base],
              stops: const [0.35, 0.5, 0.65],
              transform: _Slide(dx),
            ).createShader(rect);
          },
          child: child,
        ),
        child: widget.child,
      ),
    );
  }
}

class _Slide extends GradientTransform {
  const _Slide(this.dx);
  final double dx;

  @override
  Matrix4? transform(Rect bounds, {TextDirection? textDirection}) =>
      Matrix4.translationValues(dx, 0, 0);
}

class SkeletonBox extends StatelessWidget {
  const SkeletonBox({super.key, this.width, this.height = 16, this.radius = 10});

  final double? width;
  final double height;
  final double radius;

  @override
  Widget build(BuildContext context) => Container(
    width: width,
    height: height,
    decoration: BoxDecoration(color: Colors.black, borderRadius: BorderRadius.circular(radius)),
  );
}

/// A glass card holding skeleton rows, the default loading look for lists.
class SkeletonCard extends StatelessWidget {
  const SkeletonCard({super.key, this.lines = 2, this.leading = true, this.height});

  final int lines;
  final bool leading;
  final double? height;

  @override
  Widget build(BuildContext context) {
    return Glass(
      padding: const EdgeInsets.all(18),
      child: SizedBox(
        height: height,
        child: Shimmer(
          child: Row(
            children: [
              if (leading) ...[
                const SkeletonBox(width: 44, height: 44, radius: 22),
                const SizedBox(width: 14),
              ],
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    const SkeletonBox(width: 140, height: 14),
                    for (var i = 1; i < lines; i++) ...[
                      const SizedBox(height: 10),
                      SkeletonBox(width: i.isOdd ? 200 : 90, height: 12),
                    ],
                  ],
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class SkeletonList extends StatelessWidget {
  const SkeletonList({super.key, this.count = 4, this.header = false});

  final int count;
  final bool header;

  @override
  Widget build(BuildContext context) {
    return Column(
      children: [
        if (header) ...[
          const SkeletonCard(lines: 3, leading: false, height: 110),
          const SizedBox(height: 14),
        ],
        for (var i = 0; i < count; i++) ...[const SkeletonCard(), const SizedBox(height: 12)],
      ],
    );
  }
}
