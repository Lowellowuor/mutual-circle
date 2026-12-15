import 'dart:async';

import 'package:material_ui/material_ui.dart';

import '../../../app/app_state.dart';
import '../../../app/routes.dart';
import '../../../app/theme/app_theme.dart';
import '../../../app/theme/colors.dart';
import '../../../core/api/api.dart';
import '../../../core/browser.dart';
import '../../../core/format/format.dart';
import '../../../core/haptics.dart';
import '../../../core/models/category.dart';
import '../../../core/models/giving.dart';
import '../../../widgets/animated_tick.dart';
import '../../../widgets/app_scaffold.dart';
import '../../../widgets/buttons.dart';
import '../../../widgets/glass.dart';
import '../../../widgets/glass_sheet.dart';
import '../../../widgets/logo.dart';
import '../../common/share_sheet.dart';

enum _Stage { checkout, processing, success, failed }

/// Opens Paystack checkout, verifies on return, then shows Success or Failed.
class PaymentScreen extends StatefulWidget {
  const PaymentScreen({
    super.key,
    required this.checkout,
    required this.target,
    this.monthly = false,
  });

  final CheckoutSession checkout;
  final GiveTarget target;
  final bool monthly;

  @override
  State<PaymentScreen> createState() => _PaymentScreenState();
}

class _PaymentScreenState extends State<PaymentScreen> {
  _Stage _stage = _Stage.checkout;
  String? _failReason;
  Timer? _poll;
  AppLifecycleListener? _life;
  int _tries = 0;
  bool _checking = false;

  static const _pollEvery = Duration(seconds: 3);
  static const _maxTries = 40;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) => _openCheckout());
  }

  @override
  void dispose() {
    _poll?.cancel();
    _life?.dispose();
    super.dispose();
  }

  Future<void> _openCheckout() async {
    if (widget.checkout.isDemo) {
      final paid = await confirmSheet(
        context,
        title: 'Demo checkout',
        message: 'Demo mode: no money moves. Pay ${Fmt.ksh(widget.checkout.amount)}?',
        confirmLabel: 'Pay ${Fmt.ksh(widget.checkout.amount)}',
        icon: Icons.lock_outline_rounded,
      );
      if (!mounted) return;
      if (!paid) return _fail('The payment was cancelled.');
      setState(() => _stage = _Stage.processing);
      await _check();
      return;
    }
    final opened = await Browser.openInApp(widget.checkout.checkoutUrl);
    if (!mounted) return;
    if (!opened) return _fail('We could not open Paystack.');
    setState(() => _stage = _Stage.processing);
    _life ??= AppLifecycleListener(onResume: _check);
    _poll?.cancel();
    _tries = 0;
    _poll = Timer.periodic(_pollEvery, (_) => _check());
  }

  Future<void> _check() async {
    if (_checking || _stage == _Stage.success || _stage == _Stage.failed) return;
    _checking = true;
    try {
      final r = await context.api.verifyPayment(widget.checkout.reference);
      if (!mounted) return;
      switch (r.status) {
        case PaymentStatus.paid:
          _poll?.cancel();
          unawaited(Browser.close());
          Haptic.success();
          setState(() => _stage = _Stage.success);
        case PaymentStatus.failed || PaymentStatus.refunded:
          _poll?.cancel();
          unawaited(Browser.close());
          _fail('Paystack did not take the payment.');
        case PaymentStatus.pending:
          if (++_tries >= _maxTries) {
            _poll?.cancel();
            _fail(
              'We could not confirm the payment yet. If money left your account it will show in your receipts.',
            );
          }
      }
    } on ApiException catch (e) {
      if (!mounted) return;
      if (!e.isOffline && e.kind != ApiErrorKind.server && e.kind != ApiErrorKind.notFound) {
        _poll?.cancel();
        _fail(e.message);
      }
    } finally {
      _checking = false;
    }
  }

  void _fail(String reason) {
    Haptic.error();
    setState(() {
      _stage = _Stage.failed;
      _failReason = reason;
    });
  }

  @override
  Widget build(BuildContext context) {
    return PopScope(
      canPop: _stage != _Stage.processing,
      child: AppScaffold(
        blobs: 3,
        showBack: _stage == _Stage.failed,
        body: AnimatedSwitcher(
          duration: const Duration(milliseconds: 450),
          switchInCurve: Curves.easeOutCubic,
          transitionBuilder: (c, a) => FadeTransition(
            opacity: a,
            child: SlideTransition(
              position: Tween(begin: const Offset(0, 0.04), end: Offset.zero).animate(a),
              child: c,
            ),
          ),
          child: KeyedSubtree(key: ValueKey(_stage), child: _body(context)),
        ),
      ),
    );
  }

  Widget _body(BuildContext context) {
    final amount = Fmt.ksh(widget.checkout.amount);
    switch (_stage) {
      case _Stage.checkout:
      case _Stage.processing:
        return _Centered(
          top: const _Pulse(child: CircleLogo(size: 110)),
          title: 'Processing.',
          message: widget.checkout.isDemo
              ? 'Confirming your demo gift.'
              : 'Finish paying in Paystack. We will confirm it here.',
          actions: [
            if (!widget.checkout.isDemo && _stage == _Stage.processing) ...[
              AppButton.secondary(
                label: 'Open checkout again',
                icon: Icons.open_in_new_rounded,
                onTap: _openCheckout,
              ),
              const SizedBox(height: 8),
              LinkButton(label: 'Cancel', onTap: () => _fail('The payment was cancelled.')),
            ],
          ],
        );
      case _Stage.success:
        return _Centered(
          top: const SuccessMark(size: 128),
          title: 'Thank you.',
          message: widget.monthly
              ? '$amount a month is now going to ${widget.target.label.toLowerCase()}.'
              : '$amount is in the circle. It will show on the public ledger.',
          actions: [
            AppButton(label: 'Done', icon: Icons.check_rounded, onTap: () => context.backToRoot()),
            const SizedBox(height: 12),
            AppButton.secondary(
              label: 'Share',
              icon: Icons.ios_share_rounded,
              onTap: () => showShareSheet(
                context,
                'I just gave to Mutual Circle, an anonymous giving circle in Nairobi. Every shilling is on a public ledger.',
              ),
            ),
          ],
        );
      case _Stage.failed:
        return _Centered(
          top: const Glass(
            radius: 56,
            child: SizedBox.square(
              dimension: 112,
              child: Icon(Icons.close_rounded, size: 52, color: AppColors.danger),
            ),
          ),
          title: 'Payment failed.',
          message: _failReason ?? 'No money was taken.',
          actions: [
            AppButton(label: 'Try again', icon: Icons.refresh_rounded, onTap: () => context.back()),
            const SizedBox(height: 8),
            LinkButton(label: 'Done', onTap: () => context.backToRoot()),
          ],
        );
    }
  }
}

class _Centered extends StatelessWidget {
  const _Centered({
    required this.top,
    required this.title,
    required this.message,
    required this.actions,
  });

  final Widget top;
  final String title;
  final String message;
  final List<Widget> actions;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: EdgeInsets.fromLTRB(24, 0, 24, 24 + MediaQuery.paddingOf(context).bottom),
      child: Column(
        children: [
          const Spacer(flex: 2),
          top,
          const SizedBox(height: 32),
          Semantics(
            liveRegion: true,
            child: Text(title, style: context.text.displayMedium, textAlign: TextAlign.center),
          ),
          const SizedBox(height: 12),
          Text(
            message,
            style: context.text.bodyLarge?.copyWith(color: context.palette.muted),
            textAlign: TextAlign.center,
          ),
          const Spacer(flex: 3),
          ...actions,
        ],
      ),
    );
  }
}

/// Gentle breathing scale while waiting.
class _Pulse extends StatefulWidget {
  const _Pulse({required this.child});

  final Widget child;

  @override
  State<_Pulse> createState() => _PulseState();
}

class _PulseState extends State<_Pulse> with SingleTickerProviderStateMixin {
  late final _c = AnimationController(vsync: this, duration: const Duration(milliseconds: 1400))
    ..repeat(reverse: true);
  late final _a = CurvedAnimation(parent: _c, curve: Curves.easeInOut);

  @override
  void dispose() {
    _a.dispose();
    _c.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) =>
      ScaleTransition(scale: Tween(begin: 0.94, end: 1.04).animate(_a), child: widget.child);
}
