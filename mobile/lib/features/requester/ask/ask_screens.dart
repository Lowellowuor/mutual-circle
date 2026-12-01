import 'package:material_ui/material_ui.dart';

import '../../../app/app_state.dart';
import '../../../core/models/category.dart';
import '../../../core/models/help_request.dart';
import 'ask_bill_screen.dart';
import 'ask_food_screen.dart';
import 'ask_power_screen.dart';

/// The first screen of the "Ask for ..." flow for [c].
Widget askScreenFor(HelpCategory c) => switch (c) {
  HelpCategory.food => const AskFoodScreen(),
  HelpCategory.power => const AskPowerScreen(),
  HelpCategory.school => const AskBillScreen(category: HelpCategory.school),
  HelpCategory.health => const AskBillScreen(category: HelpCategory.health),
};

/// Loads the requester's limit for [c].
Future<CategoryLimit> loadLimit(BuildContext context, HelpCategory c) async {
  final all = await context.api.getLimits();
  return all.firstWhere(
    (l) => l.category == c,
    orElse: () =>
        CategoryLimit(category: c, minAmount: 0, maxAmount: 0, frequency: '', remaining: 0),
  );
}
