import 'package:material_ui/material_ui.dart';

import '../../app/routes.dart';
import '../../app/theme/app_theme.dart';
import '../../core/haptics.dart';
import '../../widgets/app_scaffold.dart';
import '../../widgets/glass.dart';
import '../../widgets/motion.dart';
import '../../widgets/tiles.dart';
import 'helplines_screen.dart';
import 'privacy_screen.dart';

class HelpScreen extends StatelessWidget {
  const HelpScreen({super.key});

  static const _faq = [
    (
      'What is Mutual Circle?',
      'A giving circle in Nairobi. Donors give into one shared pool. People who need help ask for food, power, school fees or hospital bills. Staff check each request and pay it.',
    ),
    (
      'Is it really anonymous?',
      'Yes. Everyone uses a nickname. Donors never learn who was helped, and people who ask never learn who gave. The public ledger never shows names or nicknames.',
    ),
    (
      'Where does my money go?',
      'Into the pool, or to the category or campaign you chose. Every payment in and out is written on the public ledger.',
    ),
    (
      'How is payment handled?',
      'Paystack runs the checkout. The app never sees your card or M-Pesa details.',
    ),
    (
      'How long does a request take?',
      'Most requests are checked within a day. You get a notification at every step.',
    ),
    (
      'How do I collect a food bundle?',
      'Go to the Chui locker shown in Pickups, enter your PIN or scan the QR code, and the door opens.',
    ),
    (
      'Why was my request declined?',
      'Usually because it was above your limit or the photo was unclear. The request screen tells you why and what to do next.',
    ),
    ('Can I delete my account?', 'Yes. Go to Settings, then Delete account.'),
  ];

  @override
  Widget build(BuildContext context) {
    return AppScaffold(
      blobs: 2,
      body: ListView(
        padding: pagePadding,
        children: [
          const FadeUp(child: PageTitle('Help.')),
          const SizedBox(height: 24),
          for (var i = 0; i < _faq.length; i++) ...[
            FadeUp(
              index: i + 1,
              child: _Faq(q: _faq[i].$1, a: _faq[i].$2),
            ),
            const SizedBox(height: 10),
          ],
          const SectionLabel('More'),
          GlassTile(
            icon: Icons.phone_in_talk_outlined,
            title: 'Helplines',
            subtitle: 'Free support lines in Kenya',
            onTap: () => context.push(const HelplinesScreen()),
          ),
          const SizedBox(height: 10),
          GlassTile(
            icon: Icons.shield_outlined,
            title: 'Privacy & terms',
            onTap: () => context.push(const PrivacyScreen()),
          ),
        ],
      ),
    );
  }
}

class _Faq extends StatefulWidget {
  const _Faq({required this.q, required this.a});

  final String q;
  final String a;

  @override
  State<_Faq> createState() => _FaqState();
}

class _FaqState extends State<_Faq> {
  bool _open = false;

  @override
  Widget build(BuildContext context) {
    return Semantics(
      expanded: _open,
      button: true,
      child: GlassCard(
        padding: const EdgeInsets.all(18),
        radius: 26,
        onTap: () {
          Haptic.select();
          setState(() => _open = !_open);
        },
        child: AnimatedSize(
          duration: const Duration(milliseconds: 280),
          curve: Curves.easeOutCubic,
          alignment: Alignment.topCenter,
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                children: [
                  Expanded(child: Text(widget.q, style: context.text.titleMedium)),
                  AnimatedRotation(
                    turns: _open ? 0.5 : 0,
                    duration: const Duration(milliseconds: 280),
                    child: Icon(Icons.expand_more_rounded, color: context.palette.muted),
                  ),
                ],
              ),
              if (_open) ...[
                const SizedBox(height: 10),
                Text(widget.a, style: context.text.bodyMedium),
              ],
            ],
          ),
        ),
      ),
    );
  }
}
