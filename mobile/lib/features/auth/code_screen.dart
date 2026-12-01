import 'dart:async';

import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';

import '../../app/app_state.dart';
import '../../app/routes.dart';
import '../../app/theme/app_theme.dart';
import '../../core/api/api.dart';
import '../../core/api/mock_data.dart';
import '../../core/haptics.dart';
import '../../widgets/animated_tick.dart';
import '../../widgets/app_scaffold.dart';
import '../../widgets/buttons.dart';
import '../../widgets/code_input.dart';
import '../../widgets/number_keypad.dart';
import '../../widgets/tiles.dart';
import '../../widgets/toast.dart';

/// 6-digit code entry with a glass keypad, paste and a resend countdown.
/// Used for the email code, the SMS code and changing phone.
class CodeScreen extends StatefulWidget {
  const CodeScreen({
    super.key,
    required this.title,
    required this.sentTo,
    required this.onVerify,
    required this.onResend,
  });

  final String title;

  /// Masked email or phone shown under the title.
  final String sentTo;

  /// Checks the code. Returns the screen to show next. Throws when wrong.
  final Future<Widget?> Function(String code) onVerify;
  final Future<void> Function() onResend;

  @override
  State<CodeScreen> createState() => _CodeScreenState();
}

class _CodeScreenState extends State<CodeScreen> {
  static const _len = 6;
  static const _resendAfter = 30;

  String _code = '';
  bool _error = false;
  bool _busy = false;
  bool _ok = false;
  int _wait = _resendAfter;
  Timer? _timer;

  @override
  void initState() {
    super.initState();
    _startTimer();
  }

  @override
  void dispose() {
    _timer?.cancel();
    super.dispose();
  }

  void _startTimer() {
    _timer?.cancel();
    setState(() => _wait = _resendAfter);
    _timer = Timer.periodic(const Duration(seconds: 1), (t) {
      if (!mounted) return;
      setState(() => _wait--);
      if (_wait <= 0) t.cancel();
    });
  }

  void _digit(String d) {
    if (_busy || _ok || _code.length >= _len) return;
    setState(() {
      _error = false;
      _code += d;
    });
    if (_code.length == _len) _verify();
  }

  void _back() {
    if (_busy || _ok || _code.isEmpty) return;
    setState(() {
      _error = false;
      _code = _code.substring(0, _code.length - 1);
    });
  }

  Future<void> _paste() async {
    final data = await Clipboard.getData(Clipboard.kTextPlain);
    final digits = (data?.text ?? '').replaceAll(RegExp(r'\D'), '');
    if (!mounted) return;
    if (digits.length < _len) {
      showToast(context, 'No 6-digit code to paste.');
      return;
    }
    setState(() {
      _error = false;
      _code = digits.substring(0, _len);
    });
    unawaited(_verify());
  }

  void _fill(String code) {
    if (_busy || _ok) return;
    setState(() => _code = code);
    unawaited(_verify());
  }

  Future<void> _verify() async {
    setState(() => _busy = true);
    try {
      final next = await widget.onVerify(_code);
      if (!mounted) return;
      Haptic.success();
      setState(() {
        _busy = false;
        _ok = true;
      });
      await Future<void>.delayed(const Duration(milliseconds: 700));
      if (!mounted) return;
      if (next == null) {
        context.back(true);
      } else {
        await context.resetTo(next);
      }
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _busy = false;
        _code = '';
        _error = e is ApiException && e.kind == ApiErrorKind.invalid;
      });
      showError(context, e);
    }
  }

  Future<void> _resend() async {
    try {
      await widget.onResend();
      if (!mounted) return;
      _startTimer();
      showToast(context, 'New code sent.', kind: ToastKind.success);
    } catch (e) {
      if (mounted) showError(context, e);
    }
  }

  @override
  Widget build(BuildContext context) {
    final demo = context.api.isDemo;
    return AppScaffold(
      blobs: 2,
      body: LayoutBuilder(
        builder: (context, c) => SingleChildScrollView(
          padding: const EdgeInsets.fromLTRB(20, 8, 20, 16),
          child: ConstrainedBox(
            constraints: BoxConstraints(minHeight: c.maxHeight - 24),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                PageTitle(
                  widget.title,
                  size: PageTitleSize.medium,
                  subtitle: 'We sent a code to ${widget.sentTo}',
                ),
                const SizedBox(height: 28),
                CodeInput(value: _code, error: _error, onLongPress: _paste),
                SizedBox(height: 56, child: Center(child: _status(context, demo))),
                NumberKeypad(
                  onDigit: _digit,
                  onBackspace: _back,
                  leading: KeypadTextKey(
                    label: 'Paste',
                    icon: Icons.content_paste_rounded,
                    onTap: _paste,
                  ),
                ),
                const SizedBox(height: 8),
                Center(
                  child: _wait > 0
                      ? Padding(
                          padding: const EdgeInsets.all(10),
                          child: Text('Resend code in ${_wait}s', style: context.text.bodyMedium),
                        )
                      : LinkButton(label: 'Resend code', onTap: _resend),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }

  Widget _status(BuildContext context, bool demo) {
    if (_ok) return const AnimatedTick(size: 32);
    if (_busy) {
      return const SizedBox.square(
        dimension: 22,
        child: CircularProgressIndicator(strokeWidth: 2.4),
      );
    }
    if (demo) {
      return GestureDetector(
        onTap: () => _fill(MockData.demoCode),
        child: const StatusPill(
          label: 'Demo code: ${MockData.demoCode}',
          icon: Icons.touch_app_outlined,
        ),
      );
    }
    return const SizedBox();
  }
}
