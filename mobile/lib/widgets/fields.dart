import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';

import '../app/theme/colors.dart';
import 'glass.dart';

/// Glass text field with a label above and an error line below.
class GlassTextField extends StatelessWidget {
  const GlassTextField({
    super.key,
    required this.controller,
    this.label,
    this.hint,
    this.error,
    this.helper,
    this.icon,
    this.keyboardType,
    this.textInputAction,
    this.inputFormatters,
    this.maxLength,
    this.autofocus = false,
    this.onChanged,
    this.onSubmitted,
    this.textCapitalization = TextCapitalization.none,
    this.autofillHints,
    this.prefix,
    this.maxLines = 1,
    this.focusNode,
  });

  final TextEditingController controller;
  final String? label;
  final String? hint;
  final String? error;
  final String? helper;
  final IconData? icon;
  final TextInputType? keyboardType;
  final TextInputAction? textInputAction;
  final List<TextInputFormatter>? inputFormatters;
  final int? maxLength;
  final bool autofocus;
  final ValueChanged<String>? onChanged;
  final ValueChanged<String>? onSubmitted;
  final TextCapitalization textCapitalization;
  final Iterable<String>? autofillHints;
  final Widget? prefix;
  final int maxLines;
  final FocusNode? focusNode;

  @override
  Widget build(BuildContext context) {
    final p = Palette.of(context);
    final t = Theme.of(context).textTheme;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        if (label != null)
          Padding(
            padding: const EdgeInsets.only(left: 6, bottom: 8),
            child: Text(label!, style: t.titleSmall),
          ),
        AnimatedContainer(
          duration: const Duration(milliseconds: 200),
          decoration: BoxDecoration(
            borderRadius: BorderRadius.circular(24),
            border: Border.all(
              color: error != null ? AppColors.danger : Colors.transparent,
              width: 1.5,
            ),
          ),
          child: Glass(
            radius: 24,
            shadow: false,
            padding: const EdgeInsets.symmetric(horizontal: 18, vertical: 4),
            child: Row(
              children: [
                if (icon != null) ...[
                  Icon(icon, color: p.muted, size: 22),
                  const SizedBox(width: 12),
                ],
                ?prefix,
                Expanded(
                  child: TextField(
                    controller: controller,
                    focusNode: focusNode,
                    autofocus: autofocus,
                    keyboardType: keyboardType,
                    textInputAction: textInputAction,
                    inputFormatters: [
                      ...?inputFormatters,
                      if (maxLength != null) LengthLimitingTextInputFormatter(maxLength),
                    ],
                    onChanged: onChanged,
                    onSubmitted: onSubmitted,
                    textCapitalization: textCapitalization,
                    autofillHints: autofillHints,
                    maxLines: maxLines,
                    minLines: 1,
                    autocorrect: false,
                    enableSuggestions: false,
                    style: t.bodyLarge?.copyWith(color: p.text, fontWeight: FontWeight.w500),
                    cursorColor: AppColors.accent,
                    decoration: InputDecoration(
                      hintText: hint,
                      hintStyle: t.bodyLarge?.copyWith(color: p.muted.withValues(alpha: 0.7)),
                      border: InputBorder.none,
                      isDense: false,
                      contentPadding: const EdgeInsets.symmetric(vertical: 18),
                    ),
                  ),
                ),
              ],
            ),
          ),
        ),
        AnimatedSize(
          duration: const Duration(milliseconds: 200),
          curve: Curves.easeOut,
          child: (error ?? helper) == null
              ? const SizedBox(width: double.infinity)
              : Padding(
                  padding: const EdgeInsets.only(left: 6, top: 8),
                  child: Row(
                    children: [
                      if (error != null) ...[
                        const Icon(Icons.error_outline_rounded, size: 16, color: AppColors.danger),
                        const SizedBox(width: 6),
                      ],
                      Expanded(
                        child: Text(
                          error ?? helper!,
                          style: t.bodySmall?.copyWith(
                            color: error != null ? AppColors.danger : p.muted,
                          ),
                        ),
                      ),
                    ],
                  ),
                ),
        ),
      ],
    );
  }
}

/// Digits only.
final digitsOnly = FilteringTextInputFormatter.digitsOnly;

/// Kenyan phone input: flag, +254, then 9 digits shown as "712 345 678".
class PhoneField extends StatelessWidget {
  const PhoneField({
    super.key,
    required this.controller,
    this.error,
    this.label = 'Phone number',
    this.onSubmitted,
    this.autofocus = false,
  });

  final TextEditingController controller;
  final String? error;
  final String label;
  final ValueChanged<String>? onSubmitted;
  final bool autofocus;

  @override
  Widget build(BuildContext context) {
    final p = Palette.of(context);
    return GlassTextField(
      controller: controller,
      label: label,
      hint: '712 345 678',
      error: error,
      autofocus: autofocus,
      keyboardType: TextInputType.phone,
      textInputAction: TextInputAction.done,
      onSubmitted: onSubmitted,
      autofillHints: const [AutofillHints.telephoneNumberNational],
      inputFormatters: [
        digitsOnly,
        LengthLimitingTextInputFormatter(9),
        const PhoneGroupsFormatter(),
      ],
      prefix: Padding(
        padding: const EdgeInsets.only(right: 12),
        child: Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            const KenyaFlag(width: 26),
            const SizedBox(width: 8),
            Text('+254', style: Theme.of(context).textTheme.titleMedium),
            const SizedBox(width: 12),
            Container(width: 1, height: 26, color: p.muted.withValues(alpha: 0.3)),
          ],
        ),
      ),
    );
  }
}

/// Shows the 9 local digits as "712 345 678".
class PhoneGroupsFormatter extends TextInputFormatter {
  const PhoneGroupsFormatter();

  @override
  TextEditingValue formatEditUpdate(TextEditingValue oldValue, TextEditingValue newValue) {
    final digits = newValue.text.replaceAll(RegExp(r'\D'), '');
    final b = StringBuffer();
    for (var i = 0; i < digits.length; i++) {
      if (i == 3 || i == 6) b.write(' ');
      b.write(digits[i]);
    }
    final text = b.toString();
    return TextEditingValue(
      text: text,
      selection: TextSelection.collapsed(offset: text.length),
    );
  }
}

/// Simplified Kenyan flag: black, red and green bands with white edges
/// and a red shield.
class KenyaFlag extends StatelessWidget {
  const KenyaFlag({super.key, this.width = 28});

  final double width;

  @override
  Widget build(BuildContext context) {
    return Semantics(
      label: 'Kenya',
      child: ClipRRect(
        borderRadius: BorderRadius.circular(4),
        child: CustomPaint(size: Size(width, width * 2 / 3), painter: _FlagPainter()),
      ),
    );
  }
}

class _FlagPainter extends CustomPainter {
  @override
  void paint(Canvas canvas, Size s) {
    final h = s.height;
    final w = s.width;
    final band = h / 3;
    final edge = h * 0.06;
    canvas.drawRect(Rect.fromLTWH(0, 0, w, h), Paint()..color = Colors.white);
    canvas.drawRect(Rect.fromLTWH(0, 0, w, band - edge), Paint()..color = Colors.black);
    canvas.drawRect(
      Rect.fromLTWH(0, band + edge, w, band - edge * 2),
      Paint()..color = const Color(0xFFBB0000),
    );
    canvas.drawRect(
      Rect.fromLTWH(0, band * 2 + edge, w, band - edge),
      Paint()..color = const Color(0xFF006600),
    );
    final shield = Rect.fromCenter(center: Offset(w / 2, h / 2), width: w * 0.24, height: h * 0.8);
    canvas.drawOval(shield, Paint()..color = const Color(0xFFBB0000));
    canvas.drawOval(
      Rect.fromCenter(
        center: shield.center,
        width: shield.width * 0.3,
        height: shield.height * 0.55,
      ),
      Paint()..color = Colors.black,
    );
    canvas.drawLine(
      Offset(shield.center.dx, shield.top + 1),
      Offset(shield.center.dx, shield.bottom - 1),
      Paint()
        ..color = Colors.white
        ..strokeWidth = w * 0.025,
    );
  }

  @override
  bool shouldRepaint(covariant CustomPainter oldDelegate) => false;
}
