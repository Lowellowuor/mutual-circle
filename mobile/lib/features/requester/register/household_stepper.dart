import 'package:material_ui/material_ui.dart';

import '../../../app/theme/app_theme.dart';
import '../../../widgets/glass.dart';

/// Big number with minus / plus glass buttons. 1 to 20.
class HouseholdStepper extends StatelessWidget {
  const HouseholdStepper({
    super.key,
    required this.value,
    required this.onChanged,
    this.min = 1,
    this.max = 20,
  });

  final int value;
  final ValueChanged<int> onChanged;
  final int min;
  final int max;

  @override
  Widget build(BuildContext context) {
    return Semantics(
      label: 'Household size',
      value: '$value',
      increasedValue: '${value + 1}',
      decreasedValue: '${value - 1}',
      onIncrease: value < max ? () => onChanged(value + 1) : null,
      onDecrease: value > min ? () => onChanged(value - 1) : null,
      child: GlassCard(
        radius: 32,
        padding: const EdgeInsets.symmetric(horizontal: 20, vertical: 24),
        child: Row(
          children: [
            GlassIconButton(
              icon: Icons.remove_rounded,
              size: 56,
              semanticLabel: 'Fewer',
              onTap: value > min ? () => onChanged(value - 1) : null,
            ),
            Expanded(
              child: Column(
                children: [
                  AnimatedSwitcher(
                    duration: const Duration(milliseconds: 200),
                    transitionBuilder: (c, a) => ScaleTransition(scale: a, child: c),
                    child: Text('$value', key: ValueKey(value), style: context.text.displayLarge),
                  ),
                  Text(value == 1 ? 'person' : 'people', style: context.text.bodyMedium),
                ],
              ),
            ),
            GlassIconButton(
              icon: Icons.add_rounded,
              size: 56,
              semanticLabel: 'More',
              onTap: value < max ? () => onChanged(value + 1) : null,
            ),
          ],
        ),
      ),
    );
  }
}
