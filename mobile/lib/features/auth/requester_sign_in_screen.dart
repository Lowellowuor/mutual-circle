import 'package:material_ui/material_ui.dart';

import '../../app/app_state.dart';
import '../../core/api/api.dart';
import '../start/launch.dart';
import 'phone_sign_in_screen.dart';

/// "I need help" sign-in: nickname + Kenyan phone, then the SMS code.
/// Backend: POST /tokens/otp/request, then POST /tokens/otp/verify.
class RequesterSignInScreen extends StatelessWidget {
  const RequesterSignInScreen({super.key});

  @override
  Widget build(BuildContext context) {
    final app = context.app;
    return PhoneSignInScreen(
      title: 'Ask the circle.',
      subtitle: 'Use a nickname. We text you a code.',
      codeTitle: 'Check your messages.',
      onSend: (nickname, phone) => app.api.requesterStartPhone(nickname: nickname, phone: phone),
      onVerify: (nickname, phone, code) async {
        final session = await app.api.requesterVerifyPhone(phone: phone, code: code);
        await app.signIn(session);
        await _saveNickname(app, nickname);
        return destinationFor(app);
      },
    );
  }

  /// Saves the nickname typed on the phone screen. If that fails (for example
  /// offline), signing in still works.
  static Future<void> _saveNickname(AppState app, String nickname) async {
    if (nickname.isEmpty || app.requester?.nickname == nickname) return;
    try {
      app.setRequester(await app.api.requesterSetNickname(nickname));
    } on ApiException catch (e) {
      if (e.kind == ApiErrorKind.unauthorized) rethrow;
    }
  }
}
