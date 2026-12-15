import 'dart:async';

import 'package:material_ui/material_ui.dart';

import '../../app/app_state.dart';
import '../../app/routes.dart';
import '../../app/theme/app_theme.dart';
import '../../core/api/api.dart';
import '../../core/browser.dart';
import '../../core/models/account.dart';
import '../../widgets/app_scaffold.dart';
import '../../widgets/buttons.dart';
import '../../widgets/glass_sheet.dart';
import '../../widgets/logo.dart';
import '../../widgets/motion.dart';
import '../../widgets/toast.dart';
import '../start/launch.dart';
import 'donor_email_screen.dart';
import 'donor_nickname_screen.dart';
import 'donor_phone_screen.dart';

/// "Join the circle." Phone first (the backend's donor sign-in), then email
/// and Google. The backend has no email or Google sign-in yet, so outside
/// demo mode those two show a "Coming soon" toast.
class DonorJoinScreen extends StatelessWidget {
  const DonorJoinScreen({super.key});

  /// True when email and Google can actually sign someone in.
  static bool _otherSignInReady(BuildContext context) => context.api.isDemo;

  static void _comingSoon(BuildContext context) => showToast(context, 'Coming soon');

  void _email(BuildContext context) {
    if (!_otherSignInReady(context)) return _comingSoon(context);
    context.push(const DonorEmailScreen());
  }

  Future<bool> _google(BuildContext context) async {
    if (!_otherSignInReady(context)) {
      _comingSoon(context);
      return false;
    }
    final api = context.api;
    final start = await api.donorGoogleStart();
    if (!context.mounted) return false;
    if (start.isDemo) {
      final go = await confirmSheet(
        context,
        title: 'Demo sign-in',
        message: 'In demo mode no Google account is used. Continue as a sample donor?',
        confirmLabel: 'Continue',
        icon: Icons.account_circle_outlined,
      );
      if (!go || !context.mounted) return false;
    } else {
      final opened = await Browser.openInApp(start.url);
      if (!opened) throw const ApiException(ApiErrorKind.unknown);
      if (!context.mounted) return false;
    }
    final result = start.isDemo
        ? await api.donorGoogleFinish(start.state)
        : await _waitForGoogle(context, start.state);
    if (result == null || !context.mounted) {
      if (context.mounted) showToast(context, 'Sign-in was not finished.');
      return false;
    }
    await context.app.signIn(result.session);
    if (!context.mounted) return false;
    final next = result.needsNickname || (context.app.donor?.nickname.isEmpty ?? true)
        ? const DonorNicknameScreen()
        : destinationFor(context.app);
    unawaited(context.resetTo(next));
    return true;
  }

  /// Polls until the backend has the Google result, or the user cancels.
  Future<GoogleSignInResult?> _waitForGoogle(BuildContext context, String state) async {
    final api = context.api;
    var cancelled = false;
    final sheet = showGlassSheet<void>(
      context,
      builder: (ctx) => Column(
        children: [
          const SizedBox.square(dimension: 32, child: CircularProgressIndicator(strokeWidth: 3)),
          const SizedBox(height: 20),
          Text('Finishing sign-in', style: ctx.text.headlineSmall),
          const SizedBox(height: 24),
          AppButton.secondary(label: 'Cancel', onTap: () => Navigator.of(ctx).pop()),
        ],
      ),
    ).whenComplete(() => cancelled = true);
    GoogleSignInResult? result;
    for (var i = 0; i < 60 && !cancelled; i++) {
      await Future<void>.delayed(const Duration(seconds: 2));
      if (cancelled) break;
      try {
        result = await api.donorGoogleFinish(state);
      } on ApiException catch (e) {
        if (!e.isOffline) rethrow;
      }
      if (result != null) break;
    }
    if (!cancelled && context.mounted) Navigator.of(context, rootNavigator: true).pop();
    await sheet;
    await Browser.close();
    return result;
  }

  @override
  Widget build(BuildContext context) {
    return AppScaffold(
      blobs: 0,
      bottom: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          AppButton(
            key: const ValueKey('join-phone'),
            label: 'Continue with phone',
            icon: Icons.phone_iphone_rounded,
            onTap: () => context.push(const DonorPhoneScreen()),
          ),
          const SizedBox(height: 12),
          AppButton.secondary(
            key: const ValueKey('join-email'),
            label: 'Continue with email',
            icon: Icons.mail_outline_rounded,
            onTap: () => _email(context),
          ),
          const SizedBox(height: 12),
          AppButton.secondary(
            key: const ValueKey('join-google'),
            label: 'Continue with Google',
            icon: Icons.g_mobiledata_rounded,
            onAsync: () => _google(context),
          ),
        ],
      ),
      body: ListView(
        padding: pagePadding,
        children: [
          const SizedBox(height: 24),
          const FadeUp(
            child: Align(alignment: Alignment.centerLeft, child: CircleLogo(size: 72)),
          ),
          const SizedBox(height: 28),
          const FadeUp(
            index: 1,
            child: PageTitle(
              'Join the circle.',
              size: PageTitleSize.huge,
              subtitle: 'Give anonymously. Every shilling shows on the public ledger.',
            ),
          ),
        ],
      ),
    );
  }
}
