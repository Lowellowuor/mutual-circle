import 'package:material_ui/material_ui.dart';

import '../../app/theme/app_theme.dart';
import '../../app/theme/colors.dart';

/// Avatar initial, nickname and one masked detail (email or phone).
class MeHeader extends StatelessWidget {
  const MeHeader({super.key, required this.nickname, required this.detail, required this.icon});

  final String nickname;
  final String detail;
  final IconData icon;

  @override
  Widget build(BuildContext context) {
    final initial = nickname.isEmpty ? '?' : nickname.characters.first.toUpperCase();
    return Row(
      children: [
        Container(
          width: 76,
          height: 76,
          alignment: Alignment.center,
          decoration: BoxDecoration(
            shape: BoxShape.circle,
            gradient: const LinearGradient(
              colors: [AppColors.leaf, AppColors.accent],
              begin: Alignment.topLeft,
              end: Alignment.bottomRight,
            ),
            boxShadow: [BoxShadow(color: AppColors.accent.withValues(alpha: 0.35), blurRadius: 24)],
          ),
          child: Text(initial, style: context.text.headlineMedium?.copyWith(color: AppColors.ink)),
        ),
        const SizedBox(width: 18),
        Expanded(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                nickname.isEmpty ? 'Me' : nickname,
                style: context.text.displaySmall,
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
              ),
              const SizedBox(height: 4),
              Row(
                children: [
                  Icon(icon, size: 16, color: context.palette.muted),
                  const SizedBox(width: 6),
                  Flexible(child: Text(detail, style: context.text.bodyMedium, maxLines: 1)),
                ],
              ),
            ],
          ),
        ),
      ],
    );
  }
}
