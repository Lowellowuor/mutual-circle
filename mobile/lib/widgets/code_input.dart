import 'package:material_ui/material_ui.dart';

import '../app/theme/colors.dart';
import 'glass.dart';

/// Six boxes showing the code typed on the keypad. The next empty box is
/// highlighted. Set [error] to shake and tint the boxes.
class CodeInput extends StatefulWidget {
  const CodeInput({
    super.key,
    required this.value,
    this.length = 6,
    this.error = false,
    this.onLongPress,
  });

  final String value;
  final int length;
  final bool error;

  /// Long-press pastes a code.
  final VoidCallback? onLongPress;

  @override
  State<CodeInput> createState() => _CodeInputState();
}

class _CodeInputState extends State<CodeInput> with SingleTickerProviderStateMixin {
  late final _shake = AnimationController(vsync: this, duration: const Duration(milliseconds: 450));

  @override
  void didUpdateWidget(CodeInput old) {
    super.didUpdateWidget(old);
    if (widget.error && !old.error) _shake.forward(from: 0).ignore();
  }

  @override
  void dispose() {
    _shake.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final p = Palette.of(context);
    return Semantics(
      label: 'Code, ${widget.value.length} of ${widget.length} digits entered',
      child: GestureDetector(
        onLongPress: widget.onLongPress,
        child: AnimatedBuilder(
          animation: _shake,
          builder: (_, child) {
            final t = _shake.value;
            final dx = t == 0 || t == 1 ? 0.0 : 12 * (1 - t) * (((t * 8).floor().isEven) ? 1 : -1);
            return Transform.translate(offset: Offset(dx, 0), child: child);
          },
          child: Row(
            mainAxisAlignment: MainAxisAlignment.center,
            children: [
              for (var i = 0; i < widget.length; i++) ...[
                if (i > 0) SizedBox(width: i == widget.length ~/ 2 ? 14 : 8),
                Expanded(child: _box(context, p, i)),
              ],
            ],
          ),
        ),
      ),
    );
  }

  Widget _box(BuildContext context, Palette p, int i) {
    final filled = i < widget.value.length;
    final active = i == widget.value.length;
    final borderColor = widget.error
        ? AppColors.danger
        : active
        ? AppColors.accent
        : Colors.transparent;
    return AspectRatio(
      aspectRatio: 0.82,
      child: Stack(
        fit: StackFit.expand,
        children: [
          const Glass(radius: 18, shadow: false, child: SizedBox.expand()),
          AnimatedContainer(
            duration: const Duration(milliseconds: 200),
            decoration: BoxDecoration(
              borderRadius: BorderRadius.circular(18),
              border: Border.all(color: borderColor, width: 2),
            ),
          ),
          Center(
            child: AnimatedSwitcher(
              duration: const Duration(milliseconds: 180),
              transitionBuilder: (c, a) => ScaleTransition(
                scale: Tween(
                  begin: 0.5,
                  end: 1.0,
                ).animate(CurvedAnimation(parent: a, curve: Curves.easeOutBack)),
                child: FadeTransition(opacity: a, child: c),
              ),
              child: Text(
                filled ? widget.value[i] : '',
                key: ValueKey('$i-${filled ? widget.value[i] : ''}'),
                style: Theme.of(context).textTheme.headlineMedium
                    ?.copyWith(color: widget.error ? AppColors.danger : p.text),
              ),
            ),
          ),
        ],
      ),
    );
  }
}
