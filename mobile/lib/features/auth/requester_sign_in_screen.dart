import 'package:material_ui/material_ui.dart';

import '../../app/app_state.dart';
import '../../app/routes.dart';
import '../../core/format/format.dart';
import '../../core/validation/validators.dart';
import '../../widgets/app_scaffold.dart';
import '../../widgets/buttons.dart';
import '../../widgets/fields.dart';
import '../../widgets/motion.dart';
import '../start/launch.dart';
import 'code_screen.dart';

/// "I need help" sign-in: nickname + Kenyan phone, then the SMS code.
class RequesterSignInScreen extends StatefulWidget {
  const RequesterSignInScreen({super.key});

  @override
  State<RequesterSignInScreen> createState() => _RequesterSignInScreenState();
}

class _RequesterSignInScreenState extends State<RequesterSignInScreen> {
  final _nick = TextEditingController();
  final _phone = TextEditingController();
  String? _nickErr;
  String? _phoneErr;

  @override
  void dispose() {
    _nick.dispose();
    _phone.dispose();
    super.dispose();
  }

  String get _local => Validators.normalisePhone(_phone.text);

  bool _validate() {
    setState(() {
      _nickErr = Validators.nickname(_nick.text);
      _phoneErr = Validators.kenyanPhone(_phone.text);
    });
    return _nickErr == null && _phoneErr == null;
  }

  Future<bool> _send() async {
    FocusScope.of(context).unfocus();
    await context.api.requesterStartPhone(nickname: _nick.text.trim(), phone: _local);
    return true;
  }

  void _openCode() {
    final phone = _local;
    final nick = _nick.text.trim();
    final api = context.api;
    final app = context.app;
    context.push(
      CodeScreen(
        title: 'Check your messages.',
        sentTo: Fmt.maskPhone(phone),
        onResend: () => api.requesterStartPhone(nickname: nick, phone: phone),
        onVerify: (code) async {
          final session = await api.requesterVerifyPhone(phone: phone, code: code);
          await app.signIn(session);
          return destinationFor(app);
        },
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    return AppScaffold(
      blobs: 3,
      bottom: AppButton(
        label: 'Send code',
        icon: Icons.sms_outlined,
        validate: _validate,
        onAsync: _send,
        onDone: _openCode,
        showSuccess: false,
      ),
      body: ListView(
        padding: pagePadding,
        children: [
          const FadeUp(
            child: PageTitle('Ask the circle.', subtitle: 'Use a nickname. We text you a code.'),
          ),
          const SizedBox(height: 32),
          FadeUp(
            index: 1,
            child: GlassTextField(
              controller: _nick,
              label: 'Nickname',
              hint: 'e.g. Baraka',
              helper: 'Not your real name.',
              error: _nickErr,
              icon: Icons.face_outlined,
              maxLength: 20,
              textInputAction: TextInputAction.next,
              textCapitalization: TextCapitalization.words,
              onChanged: (_) => _nickErr == null ? null : setState(() => _nickErr = null),
            ),
          ),
          const SizedBox(height: 18),
          FadeUp(
            index: 2,
            child: PhoneField(controller: _phone, error: _phoneErr),
          ),
        ],
      ),
    );
  }
}
