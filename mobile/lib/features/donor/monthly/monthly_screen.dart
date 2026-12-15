import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';

import '../../../app/app_state.dart';
import '../../../app/routes.dart';
import '../../../app/theme/app_theme.dart';
import '../../../core/format/format.dart';
import '../../../core/models/giving.dart';
import '../../../core/validation/validators.dart';
import '../../../widgets/app_scaffold.dart';
import '../../../widgets/buttons.dart';
import '../../../widgets/fields.dart';
import '../../../widgets/glass.dart';
import '../../../widgets/glass_sheet.dart';
import '../../../widgets/motion.dart';
import '../../../widgets/stat_card.dart';
import '../../../widgets/state_views.dart';
import '../../../widgets/tiles.dart';
import '../../../widgets/toast.dart';
import '../give/give_screen.dart';

/// Manage monthly giving: change amount, pause or resume, cancel.
class MonthlyScreen extends StatefulWidget {
  const MonthlyScreen({super.key});

  @override
  State<MonthlyScreen> createState() => _MonthlyScreenState();
}

class _MonthlyScreenState extends State<MonthlyScreen> {
  final _loader = GlobalKey<LoaderState<MonthlyPlan?>>();

  Future<void> _reload() async => _loader.currentState?.reload();

  Future<void> _changeAmount(MonthlyPlan plan) async {
    final api = context.api;
    final changed = await showGlassSheet<bool>(
      context,
      builder: (_) => _AmountSheet(
        initial: plan.amount,
        onSave: (v) => api.updateMonthlyPlan(amount: v),
      ),
    );
    if (changed == true && mounted) {
      showToast(context, 'Monthly amount updated.', kind: ToastKind.success);
      await _reload();
    }
  }

  Future<bool> _togglePause(MonthlyPlan plan) async {
    await context.api.updateMonthlyPlan(paused: !plan.paused);
    if (mounted) {
      showToast(
        context,
        plan.paused ? 'Monthly gift resumed.' : 'Monthly gift paused.',
        kind: ToastKind.success,
      );
    }
    await _reload();
    return true;
  }

  Future<void> _cancel() async {
    final ok = await confirmSheet(
      context,
      title: 'Cancel monthly gift?',
      message: 'No more monthly payments will be taken. You can start again any time.',
      confirmLabel: 'Cancel monthly gift',
      icon: Icons.event_busy_outlined,
      destructive: true,
    );
    if (!ok || !mounted) return;
    try {
      await context.api.cancelMonthlyPlan();
      if (!mounted) return;
      showToast(context, 'Monthly gift cancelled.', kind: ToastKind.success);
      await _reload();
    } catch (e) {
      if (mounted) showError(context, e);
    }
  }

  @override
  Widget build(BuildContext context) {
    return AppScaffold(
      blobs: 0,
      body: Loader<MonthlyPlan?>(
        key: _loader,
        load: context.api.getMonthlyPlan,
        isEmpty: (p) => p == null,
        empty: (context, _) => EmptyState(
          icon: Icons.autorenew_rounded,
          title: 'No monthly gift',
          message: 'A small gift every month keeps the circle steady.',
          actionLabel: 'Start monthly giving',
          onAction: () => context.replaceWith(const GiveScreen(monthly: true)),
        ),
        header: const [PageTitle('Monthly giving.'), SizedBox(height: 24)],
        builder: (context, plan, _) {
          final p = plan!;
          return [
            FadeUp(
              child: GlassCard(
                radius: 32,
                padding: const EdgeInsets.all(24),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Row(
                      children: [
                        Expanded(child: Text('Every month', style: context.text.bodyMedium)),
                        StatusPill(
                          label: p.paused ? 'Paused' : 'Active',
                          icon: p.paused ? Icons.pause_rounded : Icons.check_rounded,
                        ),
                      ],
                    ),
                    const SizedBox(height: 6),
                    Text(Fmt.ksh(p.amount), style: context.text.displayMedium),
                    const SizedBox(height: 12),
                    InfoRow(label: 'Goes to', value: p.target.label, icon: p.target.icon),
                    InfoRow(
                      label: p.automatic ? 'Next payment' : 'Next reminder',
                      value: p.paused ? 'Paused' : Fmt.date(p.nextCharge),
                      icon: Icons.event_outlined,
                    ),
                  ],
                ),
              ),
            ),
            const SizedBox(height: 20),
            FadeUp(
              index: 1,
              child: AppButton(
                label: 'Change amount',
                icon: Icons.edit_outlined,
                onTap: () => _changeAmount(p),
              ),
            ),
            const SizedBox(height: 12),
            FadeUp(
              index: 2,
              child: AppButton.secondary(
                label: p.paused ? 'Resume' : 'Pause',
                icon: p.paused ? Icons.play_arrow_rounded : Icons.pause_rounded,
                onAsync: () => _togglePause(p),
              ),
            ),
            const SizedBox(height: 12),
            FadeUp(
              index: 3,
              child: Center(
                child: LinkButton(label: 'Cancel monthly gift', onTap: _cancel),
              ),
            ),
          ];
        },
      ),
    );
  }
}

class _AmountSheet extends StatefulWidget {
  const _AmountSheet({required this.initial, required this.onSave});

  final int initial;
  final Future<void> Function(int) onSave;

  @override
  State<_AmountSheet> createState() => _AmountSheetState();
}

class _AmountSheetState extends State<_AmountSheet> {
  late final _c = TextEditingController(text: '${widget.initial}');
  String? _err;

  @override
  void dispose() {
    _c.dispose();
    super.dispose();
  }

  int get _v => int.tryParse(_c.text) ?? 0;

  @override
  Widget build(BuildContext context) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Text('New amount', style: context.text.headlineMedium, textAlign: TextAlign.center),
        const SizedBox(height: 20),
        GlassTextField(
          controller: _c,
          hint: '1000',
          error: _err,
          autofocus: true,
          keyboardType: TextInputType.number,
          inputFormatters: [digitsOnly, LengthLimitingTextInputFormatter(6)],
          prefix: Padding(
            padding: const EdgeInsets.only(right: 8),
            child: Text('KSh', style: context.text.titleMedium),
          ),
        ),
        const SizedBox(height: 20),
        AppButton.confirm(
          label: 'Save',
          validate: () {
            setState(() => _err = Validators.amount(_v, min: minGift, max: maxGift));
            return _err == null;
          },
          onAsync: () async {
            await widget.onSave(_v);
            return true;
          },
          onDone: () => Navigator.of(context).pop(true),
        ),
      ],
    );
  }
}
