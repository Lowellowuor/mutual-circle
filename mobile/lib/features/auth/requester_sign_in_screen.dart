import 'package:material_ui/material_ui.dart';

import '../../app/app_state.dart';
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
        return destinationFor(app);
      },
    );
  }
}
