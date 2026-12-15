import 'package:material_ui/material_ui.dart';
import 'package:qr_flutter/qr_flutter.dart';

import '../../../app/app_state.dart';
import '../../../app/theme/app_theme.dart';
import '../../../app/theme/colors.dart';
import '../../../core/browser.dart';
import '../../../core/format/format.dart';
import '../../../core/models/help_request.dart';
import '../../../widgets/app_scaffold.dart';
import '../../../widgets/buttons.dart';
import '../../../widgets/glass.dart';
import '../../../widgets/motion.dart';
import '../../../widgets/state_views.dart';
import '../../../widgets/tiles.dart';
import '../../../widgets/toast.dart';
import 'countdown_text.dart';

/// Locker, big PIN, QR code, expiry countdown and how to collect.
class PickupDetailScreen extends StatelessWidget {
  const PickupDetailScreen({super.key, required this.pickupId, this.pickup});

  final String pickupId;
  final Pickup? pickup;

  Future<Pickup> _load(BuildContext context) async {
    final all = await context.api.listPickups();
    return all.firstWhere(
      (p) => p.id == pickupId,
      orElse: () => pickup ?? (throw StateError('missing')),
    );
  }

  @override
  Widget build(BuildContext context) {
    return AppScaffold(
      blobs: 3,
      topTitle: 'Pickup',
      body: Loader<Pickup>(
        load: () => _load(context),
        builder: (context, p, _) => [
          FadeUp(
            child: PageTitle(p.locker.name, size: PageTitleSize.medium, subtitle: p.bundle.label),
          ),
          const SizedBox(height: 20),
          FadeUp(index: 1, child: _PinCard(pickup: p)),
          const SizedBox(height: 14),
          FadeUp(
            index: 2,
            child: GlassTile(
              icon: Icons.place_outlined,
              title: p.locker.address,
              subtitle: [
                p.locker.area,
                p.locker.hours,
              ].where((t) => t.isNotEmpty).join(' · '),
              trailing: const Icon(Icons.map_outlined),
              onTap: () async {
                final ok = await Browser.openExternal(
                  Uri.https('www.google.com', '/maps/search/', {
                    'api': '1',
                    'query': '${p.locker.address}, Nairobi',
                  }),
                );
                if (!ok && context.mounted) showToast(context, 'Could not open maps.');
              },
            ),
          ),
          const SectionLabel('How to collect'),
          FadeUp(
            index: 3,
            child: GlassCard(
              child: Column(
                children: [
                  for (final (i, step) in const [
                    'Go to the locker before the time runs out.',
                    'Type your PIN on the screen, or scan the QR code.',
                    'The door opens. Take your bundle and close the door.',
                  ].indexed)
                    Padding(
                      padding: const EdgeInsets.symmetric(vertical: 8),
                      child: Row(
                        children: [
                          CircleAvatar(
                            radius: 14,
                            backgroundColor: AppColors.accent,
                            child: Text(
                              '${i + 1}',
                              style: context.text.labelMedium?.copyWith(color: AppColors.ink),
                            ),
                          ),
                          const SizedBox(width: 12),
                          Expanded(child: Text(step, style: context.text.bodyLarge)),
                        ],
                      ),
                    ),
                ],
              ),
            ),
          ),
          const SizedBox(height: 20),
          AppButton.secondary(
            label: 'Need help? Call a helpline',
            icon: Icons.phone_in_talk_outlined,
            onTap: () => Browser.call('1199'),
          ),
        ],
      ),
    );
  }
}

class _PinCard extends StatelessWidget {
  const _PinCard({required this.pickup});

  final Pickup pickup;

  @override
  Widget build(BuildContext context) {
    final p = pickup;
    return GlassCard(
      radius: 32,
      padding: const EdgeInsets.all(24),
      child: Column(
        children: [
          Text('Your PIN', style: context.text.bodyMedium),
          const SizedBox(height: 6),
          Semantics(
            label: 'PIN ${p.pin.split('').join(' ')}',
            excludeSemantics: true,
            child: FittedBox(
              fit: BoxFit.scaleDown,
              child: Text(
                p.pin.split('').join(' '),
                style: context.text.displayLarge?.copyWith(
                  letterSpacing: 2,
                  fontFeatures: const [FontFeature.tabularFigures()],
                ),
              ),
            ),
          ),
          const SizedBox(height: 20),
          Container(
            padding: const EdgeInsets.all(14),
            decoration: BoxDecoration(color: Colors.white, borderRadius: BorderRadius.circular(24)),
            child: QrImageView(
              data: p.qrData,
              size: 180,
              backgroundColor: Colors.white,
              eyeStyle: const QrEyeStyle(eyeShape: QrEyeShape.circle, color: AppColors.ink),
              dataModuleStyle: const QrDataModuleStyle(
                dataModuleShape: QrDataModuleShape.circle,
                color: AppColors.ink,
              ),
              semanticsLabel: 'QR code to open the locker',
            ),
          ),
          const SizedBox(height: 18),
          if (p.collected)
            const StatusPill(label: 'Collected', icon: Icons.check_rounded)
          else
            Countdown(
              until: p.expiresAt,
              builder: (context, left) => Column(
                children: [
                  Text('Expires in', style: context.text.bodySmall),
                  Text(
                    Fmt.countdown(left),
                    style: context.text.headlineSmall?.copyWith(
                      color: left.inHours < 6 ? AppColors.warning : null,
                      fontFeatures: const [FontFeature.tabularFigures()],
                    ),
                  ),
                ],
              ),
            ),
        ],
      ),
    );
  }
}
