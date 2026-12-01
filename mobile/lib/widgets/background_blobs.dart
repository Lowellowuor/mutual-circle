import 'dart:ui' show ImageFilter;

import 'package:material_ui/material_ui.dart';

import '../app/theme/colors.dart';

/// Soft blurred green colour blobs that sit behind the glass.
/// [variant] moves them around so screens do not all look the same.
class BackgroundBlobs extends StatelessWidget {
  const BackgroundBlobs({super.key, this.variant = 0});

  final int variant;

  static const _layouts = [
    [(-0.35, -0.12, 0.95), (0.55, 0.18, 0.75), (-0.1, 0.72, 0.85)],
    [(0.45, -0.15, 0.9), (-0.45, 0.35, 0.8), (0.4, 0.8, 0.7)],
    [(-0.2, 0.05, 0.8), (0.6, 0.5, 0.9), (-0.5, 0.9, 0.7)],
    [(0.2, -0.2, 1.0), (-0.55, 0.55, 0.75), (0.6, 0.75, 0.6)],
  ];

  @override
  Widget build(BuildContext context) {
    final p = Palette.of(context);
    final layout = _layouts[variant % _layouts.length];
    final colors = [p.blobA, p.blobB, p.blobC];
    return RepaintBoundary(
      child: LayoutBuilder(
        builder: (context, c) {
          final w = c.maxWidth;
          final h = c.maxHeight;
          return ImageFiltered(
            imageFilter: ImageFilter.blur(sigmaX: 60, sigmaY: 60, tileMode: TileMode.decal),
            child: Stack(
              clipBehavior: Clip.none,
              children: [
                for (var i = 0; i < layout.length; i++)
                  Positioned(
                    left: w * layout[i].$1,
                    top: h * layout[i].$2,
                    child: Container(
                      width: w * layout[i].$3,
                      height: w * layout[i].$3,
                      decoration: BoxDecoration(shape: BoxShape.circle, color: colors[i]),
                    ),
                  ),
              ],
            ),
          );
        },
      ),
    );
  }
}
