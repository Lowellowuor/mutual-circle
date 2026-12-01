import 'package:material_ui/material_ui.dart';

import '../../widgets/glass_navbar.dart';
import '../../widgets/tab_shell.dart';
import 'give/give_screen.dart';
import 'home/donor_home_screen.dart';
import 'impact/impact_screen.dart';
import 'me/donor_me_screen.dart';

abstract final class DonorTab {
  static const home = 0;
  static const give = 1;
  static const impact = 2;
  static const me = 3;
}

class DonorShell extends StatelessWidget {
  const DonorShell({super.key});

  @override
  Widget build(BuildContext context) {
    return const TabShell(
      items: [
        NavItem('Home', Icons.home_outlined, Icons.home_rounded),
        NavItem('Give', Icons.favorite_outline_rounded, Icons.favorite_rounded),
        NavItem('Impact', Icons.insights_outlined, Icons.insights_rounded),
        NavItem('Me', Icons.person_outline_rounded, Icons.person_rounded),
      ],
      pages: [DonorHomeScreen(), GiveScreen(inTab: true), ImpactScreen(), DonorMeScreen()],
    );
  }
}
