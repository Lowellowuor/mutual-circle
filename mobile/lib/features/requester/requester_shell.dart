import 'package:material_ui/material_ui.dart';

import '../../widgets/glass_navbar.dart';
import '../../widgets/tab_shell.dart';
import 'home/requester_home_screen.dart';
import 'me/requester_me_screen.dart';
import 'pickups/pickups_screen.dart';
import 'requests/requests_screen.dart';

abstract final class RequesterTab {
  static const home = 0;
  static const requests = 1;
  static const pickups = 2;
  static const me = 3;
}

class RequesterShell extends StatelessWidget {
  const RequesterShell({super.key});

  @override
  Widget build(BuildContext context) {
    return const TabShell(
      items: [
        NavItem('Home', Icons.home_outlined, Icons.home_rounded),
        NavItem('Requests', Icons.receipt_long_outlined, Icons.receipt_long_rounded),
        NavItem('Pickups', Icons.lock_open_outlined, Icons.lock_open_rounded),
        NavItem('Me', Icons.person_outline_rounded, Icons.person_rounded),
      ],
      pages: [
        RequesterHomeScreen(),
        RequestsScreen(inTab: true),
        PickupsScreen(),
        RequesterMeScreen(),
      ],
    );
  }
}
