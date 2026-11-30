import 'package:material_ui/material_ui.dart';

import '../../app/app_state.dart';
import '../../app/routes.dart';
import '../../app/theme/app_theme.dart';
import '../../app/theme/colors.dart';
import '../../core/haptics.dart';
import '../../widgets/app_scaffold.dart';
import '../../widgets/buttons.dart';
import '../../widgets/glass.dart';
import 'role_screen.dart';

/// "How the circle works": three cards, shown on first launch only.
class IntroScreen extends StatefulWidget {
  const IntroScreen({super.key});

  @override
  State<IntroScreen> createState() => _IntroScreenState();
}

class _IntroScreenState extends State<IntroScreen> {
  final _pages = PageController();
  int _page = 0;

  static const _cards = [
    (
      Icons.all_inclusive_rounded,
      'Give into one circle.',
      'Donors give into one shared pool. No one sees who gave or who was helped.',
    ),
    (
      Icons.front_hand_outlined,
      'Ask with dignity.',
      'Food, power, school or health. Use a nickname, never your real name.',
    ),
    (
      Icons.verified_outlined,
      'Every shilling on the ledger.',
      'A public record anyone can check, and no one can quietly change.',
    ),
  ];

  @override
  void dispose() {
    _pages.dispose();
    super.dispose();
  }

  Future<void> _finish() async {
    await context.app.markIntroSeen();
    if (mounted) await context.replaceWith(const RoleScreen());
  }

  void _next() {
    if (_page == _cards.length - 1) {
      _finish();
    } else {
      _pages.nextPage(duration: const Duration(milliseconds: 420), curve: Curves.easeOutCubic);
    }
  }

  @override
  Widget build(BuildContext context) {
    final last = _page == _cards.length - 1;
    return AppScaffold(
      blobs: _page,
      showBack: false,
      actions: [
        AnimatedOpacity(
          opacity: last ? 0 : 1,
          duration: const Duration(milliseconds: 200),
          child: LinkButton(label: 'Skip', onTap: last ? null : _finish),
        ),
      ],
      bottom: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          _Dots(count: _cards.length, index: _page),
          const SizedBox(height: 24),
          AppButton(
            label: last ? 'Get started' : 'Next',
            icon: last ? Icons.arrow_forward_rounded : null,
            onTap: _next,
          ),
        ],
      ),
      body: PageView.builder(
        controller: _pages,
        itemCount: _cards.length,
        onPageChanged: (i) {
          Haptic.select();
          setState(() => _page = i);
        },
        itemBuilder: (context, i) {
          final (icon, title, body) = _cards[i];
          return AnimatedBuilder(
            animation: _pages,
            builder: (context, child) {
              final pos = _pages.hasClients && _pages.position.haveDimensions
                  ? (_pages.page ?? 0) - i
                  : 0.0;
              return Opacity(
                opacity: (1 - pos.abs() * 0.8).clamp(0, 1),
                child: Transform.scale(scale: 1 - pos.abs() * 0.08, child: child),
              );
            },
            child: Padding(
              padding: const EdgeInsets.fromLTRB(20, 24, 20, 12),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Expanded(
                    child: Glass(
                      radius: 36,
                      child: Center(
                        child: Container(
                          width: 140,
                          height: 140,
                          decoration: BoxDecoration(
                            shape: BoxShape.circle,
                            gradient: const LinearGradient(
                              colors: [AppColors.leaf, AppColors.accent],
                              begin: Alignment.topLeft,
                              end: Alignment.bottomRight,
                            ),
                            boxShadow: [
                              BoxShadow(
                                color: AppColors.accent.withValues(alpha: 0.4),
                                blurRadius: 40,
                              ),
                            ],
                          ),
                          child: Icon(icon, size: 64, color: AppColors.ink),
                        ),
                      ),
                    ),
                  ),
                  const SizedBox(height: 32),
                  Text(title, style: context.text.displaySmall),
                  const SizedBox(height: 12),
                  Text(body, style: context.text.bodyLarge?.copyWith(color: context.palette.muted)),
                ],
              ),
            ),
          );
        },
      ),
    );
  }
}

class _Dots extends StatelessWidget {
  const _Dots({required this.count, required this.index});

  final int count;
  final int index;

  @override
  Widget build(BuildContext context) {
    final p = context.palette;
    return Semantics(
      label: 'Card ${index + 1} of $count',
      child: Row(
        mainAxisAlignment: MainAxisAlignment.center,
        children: [
          for (var i = 0; i < count; i++)
            AnimatedContainer(
              duration: const Duration(milliseconds: 300),
              curve: Curves.easeOutCubic,
              margin: const EdgeInsets.symmetric(horizontal: 4),
              width: i == index ? 28 : 8,
              height: 8,
              decoration: BoxDecoration(
                color: i == index ? AppColors.accent : p.muted.withValues(alpha: 0.3),
                borderRadius: BorderRadius.circular(8),
              ),
            ),
        ],
      ),
    );
  }
}
