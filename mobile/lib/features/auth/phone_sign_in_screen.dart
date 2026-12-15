import 'package:material_ui/material_ui.dart';

import '../../app/routes.dart';
import '../../core/format/format.dart';
import '../../core/validation/validators.dart';
import '../../widgets/app_scaffold.dart';
import '../../widgets/buttons.dart';
import '../../widgets/fields.dart';
import '../../widgets/motion.dart';
import 'code_screen.dart';

/// Shared phone sign-in: nickname + Kenyan phone (flag, +254), then the
/// shared 6-digit [CodeScreen]. Used by donors and by people asking for help;
/// only the wording and the two backend calls differ.
class PhoneSignInScreen extends StatefulWidget {
  const PhoneSignInScreen({
    super.key,
    required this.title,
    required this.subtitle,
    required this.codeTitle,
    required this.onSend,
    required this.onVerify,
  });

  final String title;
  final String subtitle;

  /// Title of the code screen.
  final String codeTitle;

  /// Texts a code to +254[phone]. [phone] is 9 local digits.
  final Future<void> Function(String nickname, String phone) onSend;

  /// Checks [code] and signs in. Returns the screen to show next.
  final Future<Widget?> Function(String nickname, String phone, String code) onVerify;

  @override
  State<PhoneSignInScreen> createState() => _PhoneSignInScreenState();
}

class _PhoneSignInScreenState extends State<PhoneSignInScreen> {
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
    await widget.onSend(_nick.text.trim(), _local);
    return true;
  }

  void _openCode() {
    final phone = _local;
    final nick = _nick.text.trim();
    final send = widget.onSend;
    final verify = widget.onVerify;
    context.push(
      CodeScreen(
        title: widget.codeTitle,
        sentTo: Fmt.maskPhone(phone),
        onResend: () => send(nick, phone),
        onVerify: (code) => verify(nick, phone, code),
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
          FadeUp(child: PageTitle(widget.title, subtitle: widget.subtitle)),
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
