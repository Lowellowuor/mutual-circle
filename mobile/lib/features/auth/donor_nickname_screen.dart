import 'package:material_ui/material_ui.dart';

import '../../app/app_state.dart';
import '../../app/routes.dart';
import '../../core/validation/validators.dart';
import '../../widgets/app_scaffold.dart';
import '../../widgets/buttons.dart';
import '../../widgets/fields.dart';
import '../../widgets/motion.dart';
import '../donor/donor_shell.dart';

/// After Google sign-in: pick a nickname.
class DonorNicknameScreen extends StatefulWidget {
  const DonorNicknameScreen({super.key});

  @override
  State<DonorNicknameScreen> createState() => _DonorNicknameScreenState();
}

class _DonorNicknameScreenState extends State<DonorNicknameScreen> {
  final _nick = TextEditingController();
  String? _err;

  @override
  void dispose() {
    _nick.dispose();
    super.dispose();
  }

  bool _validate() {
    setState(() => _err = Validators.nickname(_nick.text));
    return _err == null;
  }

  Future<bool> _save() async {
    FocusScope.of(context).unfocus();
    final app = context.app;
    final p = await app.api.donorSetNickname(_nick.text.trim());
    app.setDonor(p);
    return true;
  }

  @override
  Widget build(BuildContext context) {
    return AppScaffold(
      blobs: 2,
      showBack: false,
      bottom: AppButton(
        label: 'Continue',
        icon: Icons.arrow_forward_rounded,
        validate: _validate,
        onAsync: _save,
        onDone: () => context.resetTo(const DonorShell()),
      ),
      body: ListView(
        padding: pagePadding,
        children: [
          const SizedBox(height: 16),
          const FadeUp(
            child: PageTitle('Pick a nickname.', subtitle: 'This is how the circle knows you.'),
          ),
          const SizedBox(height: 32),
          FadeUp(
            index: 1,
            child: GlassTextField(
              controller: _nick,
              label: 'Nickname',
              hint: 'e.g. Kijani',
              helper: 'Not your real name.',
              error: _err,
              icon: Icons.face_outlined,
              maxLength: 20,
              autofocus: true,
              textCapitalization: TextCapitalization.words,
              onChanged: (_) => _err == null ? null : setState(() => _err = null),
            ),
          ),
        ],
      ),
    );
  }
}
