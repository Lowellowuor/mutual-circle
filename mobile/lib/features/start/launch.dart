import 'package:material_ui/material_ui.dart';

import '../../app/app_state.dart';
import '../../core/models/account.dart';
import '../auth/donor_nickname_screen.dart';
import '../donor/donor_shell.dart';
import '../requester/register/registration_screen.dart';
import '../requester/requester_shell.dart';
import 'intro_screen.dart';
import 'role_screen.dart';

/// Where to go after start-up or sign-in.
Widget destinationFor(AppState s) {
  if (!s.introSeen) return const IntroScreen();
  switch (s.role) {
    case null:
      return const RoleScreen();
    case Role.donor:
      final d = s.donor;
      if (d != null && d.nickname.isEmpty) return const DonorNicknameScreen();
      return const DonorShell();
    case Role.requester:
      final r = s.requester;
      if (r != null && !r.registered) return const RegistrationScreen();
      return const RequesterShell();
  }
}
