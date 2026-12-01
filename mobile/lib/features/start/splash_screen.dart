import 'package:material_ui/material_ui.dart';

import '../../app/app_state.dart';
import '../../app/routes.dart';
import '../../app/theme/app_theme.dart';
import '../../widgets/background_blobs.dart';
import '../../widgets/logo.dart';
import 'launch.dart';

class SplashScreen extends StatefulWidget {
  const SplashScreen({super.key});

  @override
  State<SplashScreen> createState() => _SplashScreenState();
}

class _SplashScreenState extends State<SplashScreen> {
  @override
  void initState() {
    super.initState();
    _start();
  }

  Future<void> _start() async {
    final s = context.app;
    await Future.wait([s.restore(), Future<void>.delayed(const Duration(milliseconds: 1300))]);
    if (!mounted) return;
    await context.replaceWith(destinationFor(s));
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: context.palette.background,
      body: Stack(
        children: [
          const Positioned.fill(child: BackgroundBlobs(variant: 3)),
          Center(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                TweenAnimationBuilder<double>(
                  tween: Tween(begin: 0, end: 1),
                  duration: const Duration(milliseconds: 900),
                  curve: Curves.easeOutBack,
                  builder: (_, t, child) => Opacity(
                    opacity: t.clamp(0, 1),
                    child: Transform.scale(scale: 0.6 + 0.4 * t, child: child),
                  ),
                  child: const CircleLogo(size: 120),
                ),
                const SizedBox(height: 24),
                TweenAnimationBuilder<double>(
                  tween: Tween(begin: 0, end: 1),
                  duration: const Duration(milliseconds: 900),
                  curve: const Interval(0.4, 1, curve: Curves.easeOut),
                  builder: (_, t, child) => Opacity(
                    opacity: t,
                    child: Transform.translate(offset: Offset(0, 10 * (1 - t)), child: child),
                  ),
                  child: Text('Mutual Circle', style: context.text.headlineMedium),
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}
