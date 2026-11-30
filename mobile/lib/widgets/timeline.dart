import 'package:material_ui/material_ui.dart';

import '../app/theme/app_theme.dart';
import '../app/theme/colors.dart';

@immutable
class TimelineItem {
  const TimelineItem({
    required this.label,
    required this.done,
    this.current = false,
    this.detail,
    this.failed = false,
  });

  final String label;
  final bool done;
  final bool current;
  final String? detail;
  final bool failed;
}

/// Vertical step list: Sent -> Checking -> Approved -> Paid.
class Timeline extends StatelessWidget {
  const Timeline({super.key, required this.steps});

  final List<TimelineItem> steps;

  @override
  Widget build(BuildContext context) {
    final p = context.palette;
    return Column(
      children: [
        for (var i = 0; i < steps.length; i++)
          IntrinsicHeight(
            child: Row(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                SizedBox(
                  width: 32,
                  child: Column(
                    children: [
                      _Dot(item: steps[i], index: i),
                      if (i < steps.length - 1)
                        Expanded(
                          child: Center(
                            child: TweenAnimationBuilder<double>(
                              tween: Tween(begin: 0, end: steps[i + 1].done ? 1 : 0),
                              duration: Duration(milliseconds: 400 + i * 200),
                              curve: Curves.easeOutCubic,
                              builder: (_, v, _) => Container(
                                width: 3,
                                decoration: BoxDecoration(
                                  borderRadius: BorderRadius.circular(2),
                                  gradient: LinearGradient(
                                    begin: Alignment.topCenter,
                                    end: Alignment.bottomCenter,
                                    stops: [v, v],
                                    colors: [AppColors.accent, p.muted.withValues(alpha: 0.2)],
                                  ),
                                ),
                              ),
                            ),
                          ),
                        ),
                    ],
                  ),
                ),
                const SizedBox(width: 14),
                Expanded(
                  child: Padding(
                    padding: EdgeInsets.only(top: 4, bottom: i < steps.length - 1 ? 22 : 0),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(
                          steps[i].label,
                          style: context.text.titleMedium?.copyWith(
                            color: steps[i].failed
                                ? AppColors.danger
                                : steps[i].done
                                ? p.text
                                : p.muted,
                          ),
                        ),
                        if (steps[i].detail != null)
                          Text(steps[i].detail!, style: context.text.bodySmall),
                      ],
                    ),
                  ),
                ),
              ],
            ),
          ),
      ],
    );
  }
}

class _Dot extends StatelessWidget {
  const _Dot({required this.item, required this.index});

  final TimelineItem item;
  final int index;

  @override
  Widget build(BuildContext context) {
    final p = context.palette;
    final color = item.failed
        ? AppColors.danger
        : item.done
        ? AppColors.accent
        : Colors.transparent;
    return TweenAnimationBuilder<double>(
      tween: Tween(begin: 0.6, end: 1),
      duration: Duration(milliseconds: 300 + index * 150),
      curve: Curves.easeOutBack,
      builder: (_, s, child) => Transform.scale(scale: s, child: child),
      child: Container(
        width: 28,
        height: 28,
        decoration: BoxDecoration(
          shape: BoxShape.circle,
          color: color,
          border: Border.all(
            color: item.done || item.failed ? color : p.muted.withValues(alpha: 0.35),
            width: 2,
          ),
          boxShadow: item.current
              ? [BoxShadow(color: color.withValues(alpha: 0.5), blurRadius: 12, spreadRadius: 1)]
              : null,
        ),
        child: item.failed
            ? const Icon(Icons.close_rounded, size: 16, color: Colors.white)
            : item.done
            ? const Icon(Icons.check_rounded, size: 16, color: AppColors.ink)
            : null,
      ),
    );
  }
}
