import 'package:material_ui/material_ui.dart';

import '../../../app/app_state.dart';
import '../../../app/routes.dart';
import '../../../core/format/format.dart';
import '../../../core/validation/validators.dart';
import '../../../widgets/app_scaffold.dart';
import '../../../widgets/buttons.dart';
import '../../../widgets/fields.dart';
import '../../../widgets/motion.dart';
import '../../../widgets/toast.dart';
import '../../auth/code_screen.dart';

class ChangePhoneScreen extends StatefulWidget {
  const ChangePhoneScreen({super.key});

  @override
  State<ChangePhoneScreen> createState() => _ChangePhoneScreenState();
}

class _ChangePhoneScreenState extends State<ChangePhoneScreen> {
  final _phone = TextEditingController();
  String? _err;

  @override
  void dispose() {
    _phone.dispose();
    super.dispose();
  }

  String get _local => Validators.normalisePhone(_phone.text);

  bool _validate() {
    setState(() {
      _err = Validators.kenyanPhone(_phone.text);
      if (_err == null && _local == context.app.requester?.phoneLocal) {
        _err = 'That is already your number.';
      }
    });
    return _err == null;
  }

  Future<bool> _send() async {
    FocusScope.of(context).unfocus();
    await context.api.requesterChangePhoneStart(_local);
    return true;
  }

  Future<void> _openCode() async {
    final phone = _local;
    final app = context.app;
    final done = await context.push<bool>(
      CodeScreen(
        title: 'Check your messages.',
        sentTo: Fmt.maskPhone(phone),
        onResend: () => app.api.requesterChangePhoneStart(phone),
        onVerify: (code) async {
          app.setRequester(await app.api.requesterChangePhoneVerify(phone: phone, code: code));
          return null;
        },
      ),
    );
    if (done == true && mounted) {
      showToast(context, 'Phone number changed.', kind: ToastKind.success);
      context.back();
    }
  }

  @override
  Widget build(BuildContext context) {
    final current = context.app.requester?.phoneLocal;
    return AppScaffold(
      blobs: 2,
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
          FadeUp(
            child: PageTitle(
              'New number.',
              subtitle: current == null ? null : 'Now: ${Fmt.maskPhone(current)}',
            ),
          ),
          const SizedBox(height: 28),
          FadeUp(
            index: 1,
            child: PhoneField(controller: _phone, error: _err, label: 'New phone number'),
          ),
        ],
      ),
    );
  }
}
