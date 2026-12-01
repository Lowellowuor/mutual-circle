import 'package:material_ui/material_ui.dart';

import '../../../app/app_state.dart';
import '../../../app/routes.dart';
import '../../../app/theme/app_theme.dart';
import '../../../app/theme/colors.dart';
import '../../../core/api/mock_data.dart';
import '../../../core/haptics.dart';
import '../../../core/models/account.dart';
import '../../../core/models/category.dart';
import '../../../widgets/app_scaffold.dart';
import '../../../widgets/buttons.dart';
import '../../../widgets/glass.dart';
import '../../../widgets/tiles.dart';
import '../limits_screen.dart';
import 'household_stepper.dart';

/// Four short questions, one per screen: area, household, main need, consent.
class RegistrationScreen extends StatefulWidget {
  const RegistrationScreen({super.key});

  @override
  State<RegistrationScreen> createState() => _RegistrationScreenState();
}

class _RegistrationScreenState extends State<RegistrationScreen> {
  static const _steps = 4;

  int _step = 0;
  bool _forward = true;
  String? _area;
  int _household = 3;
  HelpCategory? _need;
  bool _consent = false;

  bool get _canContinue => switch (_step) {
    0 => _area != null,
    1 => true,
    2 => _need != null,
    _ => _consent,
  };

  void _go(int to) {
    setState(() {
      _forward = to > _step;
      _step = to;
    });
  }

  Future<bool> _submit() async {
    final app = context.app;
    final p = await app.api.submitRegistration(
      Registration(area: _area!, householdSize: _household, mainNeed: _need!, consent: _consent),
    );
    app.setRequester(p);
    return true;
  }

  @override
  Widget build(BuildContext context) {
    final last = _step == _steps - 1;
    return PopScope(
      canPop: _step == 0,
      onPopInvokedWithResult: (didPop, _) {
        if (!didPop) _go(_step - 1);
      },
      child: AppScaffold(
        blobs: _step,
        showBack: _step > 0,
        onBack: () => _go(_step - 1),
        actions: [_Progress(step: _step, total: _steps)],
        bottom: last
            ? AppButton(
                label: 'Finish',
                icon: Icons.check_rounded,
                onAsync: _canContinue ? _submit : null,
                onDone: () => context.resetTo(const LimitsScreen(afterRegistration: true)),
              )
            : AppButton(
                label: 'Continue',
                icon: Icons.arrow_forward_rounded,
                onTap: _canContinue ? () => _go(_step + 1) : null,
              ),
        body: AnimatedSwitcher(
          duration: const Duration(milliseconds: 380),
          switchInCurve: Curves.easeOutCubic,
          switchOutCurve: Curves.easeInCubic,
          transitionBuilder: (child, a) {
            final incoming = child.key == ValueKey(_step);
            final dx = (incoming == _forward) ? 0.25 : -0.25;
            return FadeTransition(
              opacity: a,
              child: SlideTransition(
                position: Tween(begin: Offset(dx, 0), end: Offset.zero).animate(a),
                child: child,
              ),
            );
          },
          child: KeyedSubtree(key: ValueKey(_step), child: _page(context)),
        ),
      ),
    );
  }

  Widget _page(BuildContext context) {
    switch (_step) {
      case 0:
        return ListView(
          padding: pagePadding,
          children: [
            const PageTitle('Where do you live?', subtitle: 'Your area in Nairobi.'),
            const SizedBox(height: 28),
            Wrap(
              spacing: 10,
              runSpacing: 10,
              children: [
                for (final a in MockData.nairobiAreas)
                  GlassChip(label: a, selected: _area == a, onTap: () => setState(() => _area = a)),
              ],
            ),
          ],
        );
      case 1:
        return ListView(
          padding: pagePadding,
          children: [
            const PageTitle('How many at home?', subtitle: 'Including you.'),
            const SizedBox(height: 40),
            HouseholdStepper(value: _household, onChanged: (v) => setState(() => _household = v)),
          ],
        );
      case 2:
        return ListView(
          padding: pagePadding,
          children: [
            const PageTitle('What do you need most?'),
            const SizedBox(height: 28),
            for (final c in HelpCategory.values) ...[
              ChoiceCard(
                title: c.label,
                subtitle: c.blurb,
                icon: c.icon,
                selected: _need == c,
                onTap: () => setState(() => _need = c),
              ),
              const SizedBox(height: 12),
            ],
          ],
        );
      default:
        return ListView(
          padding: pagePadding,
          children: [
            const PageTitle('Before we start.'),
            const SizedBox(height: 24),
            GlassCard(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  for (final line in const [
                    'I will ask only for what my household needs.',
                    'Staff may check my request, bill or meter.',
                    'My phone number is kept private and used only for codes, tokens and PINs.',
                    'Payments are recorded on the public ledger without my name.',
                  ])
                    Padding(
                      padding: const EdgeInsets.symmetric(vertical: 8),
                      child: Row(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          const Icon(
                            Icons.check_circle_outline_rounded,
                            size: 22,
                            color: AppColors.vivid,
                          ),
                          const SizedBox(width: 12),
                          Expanded(child: Text(line, style: context.text.bodyLarge)),
                        ],
                      ),
                    ),
                ],
              ),
            ),
            const SizedBox(height: 16),
            ChoiceCard(
              title: 'I agree',
              selected: _consent,
              onTap: () {
                Haptic.select();
                setState(() => _consent = !_consent);
              },
            ),
          ],
        );
    }
  }
}

class _Progress extends StatelessWidget {
  const _Progress({required this.step, required this.total});

  final int step;
  final int total;

  @override
  Widget build(BuildContext context) {
    final p = context.palette;
    return Semantics(
      label: 'Question ${step + 1} of $total',
      excludeSemantics: true,
      child: Row(
        children: [
          for (var i = 0; i < total; i++)
            AnimatedContainer(
              duration: const Duration(milliseconds: 300),
              margin: const EdgeInsets.only(left: 6),
              width: i == step ? 26 : 10,
              height: 8,
              decoration: BoxDecoration(
                color: i <= step ? AppColors.accent : p.muted.withValues(alpha: 0.3),
                borderRadius: BorderRadius.circular(8),
              ),
            ),
        ],
      ),
    );
  }
}
