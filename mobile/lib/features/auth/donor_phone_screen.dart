import 'package:material_ui/material_ui.dart';

import '../../app/app_state.dart';
import '../../core/api/api.dart';
import '../start/launch.dart';
import 'phone_sign_in_screen.dart';

/// Donor sign-in with a phone number: the same screens as "I need help".
/// Backend: POST /donor-auth/otp/request, then POST /donor-auth/otp/verify,
/// which returns the donor session kept in secure storage.
class DonorPhoneScreen extends StatelessWidget {
  const DonorPhoneScreen({super.key});

  @override
  Widget build(BuildContext context) {
    final app = context.app;
    return PhoneSignInScreen(
      title: 'Give with your phone.',
      subtitle: 'Use a nickname. We text you a code. Your number stays private.',
      codeTitle: 'Check your messages.',
      onSend: (nickname, phone) => app.api.donorStartPhone(nickname: nickname, phone: phone),
      onVerify: (nickname, phone, code) async {
        final session = await app.api.donorVerifyPhone(phone: phone, code: code);
        await app.signIn(session);
        await _saveNickname(app, nickname);
        return destinationFor(app);
      },
    );
  }

  /// Saves the nickname typed on the phone screen. If that fails (for example
  /// offline), the app asks for it again on the nickname screen.
  static Future<void> _saveNickname(AppState app, String nickname) async {
    if (nickname.isEmpty || app.donor?.nickname == nickname) return;
    try {
      app.setDonor(await app.api.donorSetNickname(nickname));
    } on ApiException catch (e) {
      if (e.kind == ApiErrorKind.unauthorized) rethrow;
    }
  }
}
