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

/// Nickname + email, then the 6-digit email code.
class DonorEmailScreen extends StatefulWidget {
  const DonorEmailScreen({super.key});

  @override
  State<DonorEmailScreen> createState() => _DonorEmailScreenState();
}

class _DonorEmailScreenState extends State<DonorEmailScreen> {
  final _nick = TextEditingController();
  final _email = TextEditingController();
  String? _nickErr;
  String? _emailErr;

  @override
  void dispose() {
    _nick.dispose();
    _email.dispose();
    super.dispose();
  }

  bool _validate() {
    setState(() {
      _nickErr = Validators.nickname(_nick.text);
      _emailErr = Validators.email(_email.text);
    });
    return _nickErr == null && _emailErr == null;
  }

  Future<bool> _send() async {
    FocusScope.of(context).unfocus();
    await context.api.donorStartEmail(nickname: _nick.text.trim(), email: _email.text.trim());
    return true;
  }

  void _openCode() {
    final email = _email.text.trim();
    final api = context.api;
    final app = context.app;
    context.push(
      CodeScreen(
        title: 'Check your email.',
        sentTo: Fmt.maskEmail(email),
        onResend: () => api.donorStartEmail(nickname: _nick.text.trim(), email: email),
        onVerify: (code) async {
          final session = await api.donorVerifyEmail(email: email, code: code);
          await app.signIn(session);
          return destinationFor(app);
        },
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    return AppScaffold(
      blobs: 1,
      bottom: AppButton(
        label: 'Send code',
        icon: Icons.send_rounded,
        validate: _validate,
        onAsync: _send,
        onDone: _openCode,
        showSuccess: false,
      ),
      body: AutofillGroup(
        child: ListView(
          padding: pagePadding,
          children: [
            const FadeUp(
              child: PageTitle('Your details.', subtitle: 'We only use your email to sign you in.'),
            ),
            const SizedBox(height: 32),
            FadeUp(
              index: 1,
              child: GlassTextField(
                controller: _nick,
                label: 'Nickname',
                hint: 'e.g. Kijani',
                helper: 'Not your real name.',
                error: _nickErr,
                icon: Icons.face_outlined,
                maxLength: 20,
                textInputAction: TextInputAction.next,
                textCapitalization: TextCapitalization.words,
                autofillHints: const [AutofillHints.nickname],
                onChanged: (_) => _nickErr == null ? null : setState(() => _nickErr = null),
              ),
            ),
            const SizedBox(height: 18),
            FadeUp(
              index: 2,
              child: GlassTextField(
                controller: _email,
                label: 'Email',
                hint: 'you@example.com',
                error: _emailErr,
                icon: Icons.mail_outline_rounded,
                keyboardType: TextInputType.emailAddress,
                textInputAction: TextInputAction.done,
                maxLength: 254,
                autofillHints: const [AutofillHints.email],
                onChanged: (_) => _emailErr == null ? null : setState(() => _emailErr = null),
              ),
            ),
          ],
        ),
      ),
    );
  }
}
