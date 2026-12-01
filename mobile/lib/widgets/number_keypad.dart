import 'package:material_ui/material_ui.dart';

import '../app/theme/colors.dart';
import 'glass.dart';
import 'pressable.dart';

/// Glass number keypad: 1-9, 0 and backspace.
class NumberKeypad extends StatelessWidget {
  const NumberKeypad({
    super.key,
    required this.onDigit,
    required this.onBackspace,
    this.leading,
    this.keyHeight = 64,
  });

  final ValueChanged<String> onDigit;
  final VoidCallback onBackspace;

  /// Optional key in the bottom-left slot (e.g. Paste).
  final Widget? leading;
  final double keyHeight;

  @override
  Widget build(BuildContext context) {
    Widget row(List<Widget> keys) => Padding(
      padding: const EdgeInsets.symmetric(vertical: 6),
      child: Row(
        children: [
          for (var i = 0; i < keys.length; i++) ...[
            if (i > 0) const SizedBox(width: 12),
            Expanded(
              child: SizedBox(height: keyHeight, child: keys[i]),
            ),
          ],
        ],
      ),
    );
    Widget digit(String d) => _Key(label: d, onTap: () => onDigit(d));
    return Column(
      mainAxisSize: MainAxisSize.min,
      children: [
        row([digit('1'), digit('2'), digit('3')]),
        row([digit('4'), digit('5'), digit('6')]),
        row([digit('7'), digit('8'), digit('9')]),
        row([
          leading ?? const SizedBox(),
          digit('0'),
          _Key(icon: Icons.backspace_outlined, semantic: 'Delete', onTap: onBackspace, plain: true),
        ]),
      ],
    );
  }
}

class _Key extends StatelessWidget {
  const _Key({this.label, this.icon, this.semantic, required this.onTap, this.plain = false});

  final String? label;
  final IconData? icon;
  final String? semantic;
  final VoidCallback onTap;
  final bool plain;

  @override
  Widget build(BuildContext context) {
    final p = Palette.of(context);
    final child = Center(
      child: label != null
          ? Text(label!, style: Theme.of(context).textTheme.headlineSmall)
          : Icon(icon, color: p.text, size: 26),
    );
    return Semantics(
      button: true,
      label: semantic ?? label,
      excludeSemantics: true,
      child: Pressable(
        onTap: onTap,
        scale: 0.92,
        child: plain ? child : Glass(radius: 24, shadow: false, child: child),
      ),
    );
  }
}

/// Small glass pill key, for "Paste" in the keypad's spare slot.
class KeypadTextKey extends StatelessWidget {
  const KeypadTextKey({super.key, required this.label, required this.onTap, this.icon});

  final String label;
  final IconData? icon;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final p = Palette.of(context);
    return Pressable(
      onTap: onTap,
      child: Center(
        child: Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            if (icon != null) ...[Icon(icon, size: 18, color: p.muted), const SizedBox(width: 4)],
            Text(label, style: Theme.of(context).textTheme.labelMedium?.copyWith(color: p.muted)),
          ],
        ),
      ),
    );
  }
}
