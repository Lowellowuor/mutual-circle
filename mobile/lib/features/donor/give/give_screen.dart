import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';

import '../../../app/app_state.dart';
import '../../../app/routes.dart';
import '../../../app/theme/app_theme.dart';
import '../../../app/theme/colors.dart';
import '../../../core/format/format.dart';
import '../../../core/models/category.dart';
import '../../../core/models/giving.dart';
import '../../../core/validation/validators.dart';
import '../../../widgets/app_scaffold.dart';
import '../../../widgets/buttons.dart';
import '../../../widgets/fields.dart';
import '../../../widgets/glass.dart';
import '../../../widgets/motion.dart';
import '../../../widgets/tab_shell.dart';
import '../../../widgets/tiles.dart';
import 'payment_screen.dart';
import 'where_screen.dart';

/// Smallest and largest single gift, in KSh.
const minGift = 50;
const maxGift = 500000;

/// Give: amount, where it goes, anonymous and monthly switches.
class GiveScreen extends StatefulWidget {
  const GiveScreen({super.key, this.inTab = false, this.target, this.monthly = false});

  final bool inTab;
  final GiveTarget? target;
  final bool monthly;

  @override
  State<GiveScreen> createState() => _GiveScreenState();
}

class _GiveScreenState extends State<GiveScreen> {
  static const _presets = [500, 1000, 2500];

  final _amount = TextEditingController(text: '1000');
  final _focus = FocusNode();
  late GiveTarget _target = widget.target ?? const GiveTarget.anywhere();
  bool _anonymous = true;
  late bool _monthly = widget.monthly;
  bool _custom = false;
  String? _error;
  CheckoutSession? _checkout;

  int get _value => int.tryParse(_amount.text) ?? 0;

  @override
  void dispose() {
    _amount.dispose();
    _focus.dispose();
    super.dispose();
  }

  void _preset(int v) {
    setState(() {
      _custom = false;
      _error = null;
      _amount.text = '$v';
    });
    _focus.unfocus();
  }

  void _customTap() {
    setState(() {
      _custom = true;
      _amount.clear();
    });
    _focus.requestFocus();
  }

  Future<void> _pickTarget() async {
    final t = await context.push<GiveTarget>(WhereScreen(current: _target));
    if (t != null && mounted) setState(() => _target = t);
  }

  bool _validate() {
    setState(() => _error = Validators.amount(_value, min: minGift, max: maxGift));
    return _error == null;
  }

  Future<bool> _start() async {
    _focus.unfocus();
    _checkout = await context.api.startGift(
      amount: _value,
      target: _target,
      anonymous: _anonymous,
      monthly: _monthly,
    );
    return true;
  }

  void _open() {
    final c = _checkout;
    if (c != null) context.push(PaymentScreen(checkout: c, target: _target, monthly: _monthly));
  }

  @override
  Widget build(BuildContext context) {
    final content = <Widget>[
      FadeUp(
        child: PageTitle(
          widget.target?.isCampaign ?? false ? 'Give to ${widget.target!.label}.' : 'Give.',
        ),
      ),
      const SizedBox(height: 20),
      FadeUp(index: 1, child: _amountCard(context)),
      const SizedBox(height: 16),
      FadeUp(
        index: 2,
        child: Wrap(
          spacing: 10,
          runSpacing: 10,
          children: [
            for (final v in _presets)
              GlassChip(
                label: Fmt.number(v),
                selected: !_custom && _value == v,
                onTap: () => _preset(v),
              ),
            GlassChip(
              label: 'Custom',
              icon: Icons.edit_outlined,
              selected: _custom || !_presets.contains(_value),
              onTap: _customTap,
            ),
          ],
        ),
      ),
      const SectionLabel('Where it goes'),
      FadeUp(
        index: 3,
        child: GlassTile(
          leading: IconBubble(_target.icon, color: AppColors.accent, iconColor: AppColors.ink),
          title: _target.label,
          subtitle: _target.isAnywhere ? 'Goes where it is needed most' : 'Change',
          onTap: _pickTarget,
        ),
      ),
      const SizedBox(height: 12),
      FadeUp(
        index: 4,
        child: SwitchTile(
          title: 'Give anonymously',
          subtitle: _anonymous ? 'Left off the leaderboard' : 'Counts if you join the leaderboard',
          icon: Icons.visibility_off_outlined,
          value: _anonymous,
          onChanged: (v) => setState(() => _anonymous = v),
        ),
      ),
      const SizedBox(height: 12),
      FadeUp(
        index: 5,
        child: SwitchTile(
          title: 'Make it monthly',
          subtitle: _monthly ? 'Every month, cancel any time' : 'One gift',
          icon: Icons.autorenew_rounded,
          value: _monthly,
          onChanged: (v) => setState(() => _monthly = v),
        ),
      ),
    ];

    final button = Column(
      mainAxisSize: MainAxisSize.min,
      children: [
        ListenableBuilder(
          listenable: _amount,
          builder: (context, _) => AppButton(
            label: _value > 0 ? 'Give ${Fmt.ksh(_value)}${_monthly ? ' a month' : ''}' : 'Give',
            icon: Icons.favorite_outline_rounded,
            validate: _validate,
            onAsync: _start,
            onDone: _open,
            showSuccess: false,
          ),
        ),
        const SizedBox(height: 12),
        Row(
          mainAxisAlignment: MainAxisAlignment.center,
          children: [
            Icon(Icons.lock_outline_rounded, size: 16, color: context.palette.muted),
            const SizedBox(width: 6),
            Text('Secure checkout by Paystack', style: context.text.bodySmall),
          ],
        ),
      ],
    );

    if (widget.inTab) {
      return GestureDetector(
        onTap: () => _focus.unfocus(),
        child: TabPage(children: [...content, const SizedBox(height: 28), button]),
      );
    }
    return AppScaffold(
      blobs: 2,
      bottom: button,
      body: GestureDetector(
        onTap: () => _focus.unfocus(),
        child: ListView(padding: pagePadding, children: content),
      ),
    );
  }

  Widget _amountCard(BuildContext context) {
    final t = context.text;
    return GlassCard(
      radius: 32,
      padding: const EdgeInsets.fromLTRB(24, 20, 24, 16),
      onTap: () => _focus.requestFocus(),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text('Amount', style: t.bodyMedium),
          Row(
            crossAxisAlignment: CrossAxisAlignment.baseline,
            textBaseline: TextBaseline.alphabetic,
            children: [
              Text('KSh ', style: t.headlineMedium?.copyWith(color: context.palette.muted)),
              Expanded(
                child: TextField(
                  controller: _amount,
                  focusNode: _focus,
                  keyboardType: TextInputType.number,
                  inputFormatters: [digitsOnly, LengthLimitingTextInputFormatter(6)],
                  style: t.displayLarge,
                  cursorColor: AppColors.accent,
                  onChanged: (_) => setState(() {
                    _error = null;
                    _custom = !_presets.contains(_value);
                  }),
                  decoration: InputDecoration(
                    border: InputBorder.none,
                    hintText: '0',
                    hintStyle: t.displayLarge?.copyWith(
                      color: context.palette.muted.withValues(alpha: 0.4),
                    ),
                    isDense: true,
                    contentPadding: const EdgeInsets.symmetric(vertical: 6),
                  ),
                ),
              ),
            ],
          ),
          AnimatedSize(
            duration: const Duration(milliseconds: 200),
            child: _error == null
                ? const SizedBox(width: double.infinity)
                : Padding(
                    padding: const EdgeInsets.only(top: 4),
                    child: Text(_error!, style: t.bodySmall?.copyWith(color: AppColors.danger)),
                  ),
          ),
        ],
      ),
    );
  }
}
