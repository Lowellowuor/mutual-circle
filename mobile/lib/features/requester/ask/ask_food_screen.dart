import 'package:material_ui/material_ui.dart';

import '../../../app/app_state.dart';
import '../../../app/routes.dart';
import '../../../core/models/category.dart';
import '../../../core/models/help_request.dart';
import '../../../widgets/app_scaffold.dart';
import '../../../widgets/buttons.dart';
import '../../../widgets/motion.dart';
import '../../../widgets/state_views.dart';
import '../../../widgets/tiles.dart';
import '../../../widgets/toast.dart';
import '../register/household_stepper.dart';
import 'review_screen.dart';

/// Ask for Food: bundle, household size, pickup locker.
class AskFoodScreen extends StatefulWidget {
  const AskFoodScreen({super.key});

  @override
  State<AskFoodScreen> createState() => _AskFoodScreenState();
}

class _AskFoodScreenState extends State<AskFoodScreen> {
  final _draft = RequestDraft(HelpCategory.food)..bundle = FoodBundle.food;

  @override
  void initState() {
    super.initState();
    _draft.householdSize = context.app.requester?.householdSize ?? 3;
  }

  bool _validate() {
    if (_draft.locker == null) {
      showToast(context, 'Choose a pickup locker.');
      return false;
    }
    return true;
  }

  @override
  Widget build(BuildContext context) {
    return AppScaffold(
      blobs: 0,
      bottom: AppButton(
        label: 'Review',
        icon: Icons.arrow_forward_rounded,
        validate: _validate,
        onTap: () => context.push(ReviewScreen(draft: _draft)),
      ),
      body: Loader<List<Locker>>(
        load: context.api.listLockers,
        header: [
          const FadeUp(child: PageTitle('Ask for food.')),
          const SectionLabel('Bundle'),
          for (final (i, b) in FoodBundle.values.indexed) ...[
            FadeUp(
              index: i + 1,
              child: ChoiceCard(
                title: b.label,
                subtitle: b.contents,
                icon: b.icon,
                selected: _draft.bundle == b,
                onTap: () => setState(() => _draft.bundle = b),
              ),
            ),
            const SizedBox(height: 12),
          ],
          const SectionLabel('People at home'),
          FadeUp(
            index: 3,
            child: HouseholdStepper(
              value: _draft.householdSize ?? 3,
              onChanged: (v) => setState(() => _draft.householdSize = v),
            ),
          ),
          const SectionLabel('Pickup locker'),
        ],
        isEmpty: (l) => l.isEmpty,
        empty: (_, _) => const EmptyState(
          icon: Icons.lock_outline_rounded,
          title: 'No lockers nearby',
          message: 'Please try again later.',
        ),
        builder: (context, lockers, _) => [
          for (var i = 0; i < lockers.length; i++) ...[
            FadeUp(
              index: i + 4,
              child: ChoiceCard(
                title: lockers[i].name,
                subtitle: '${lockers[i].address} · ${lockers[i].hours}',
                icon: Icons.lock_outline_rounded,
                selected: _draft.locker?.id == lockers[i].id,
                onTap: () => setState(() => _draft.locker = lockers[i]),
              ),
            ),
            const SizedBox(height: 12),
          ],
        ],
      ),
    );
  }
}
