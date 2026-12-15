import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';

import '../../../app/routes.dart';
import '../../../core/format/format.dart';
import '../../../core/models/category.dart';
import '../../../core/models/help_request.dart';
import '../../../core/validation/validators.dart';
import '../../../widgets/app_scaffold.dart';
import '../../../widgets/buttons.dart';
import '../../../widgets/fields.dart';
import '../../../widgets/motion.dart';
import '../../../widgets/state_views.dart';
import 'ask_screens.dart';
import 'photo_field.dart';
import 'review_screen.dart';

/// Ask for Power: KPLC meter number, amount and a photo. Staff only see the
/// request once its photo has arrived.
class AskPowerScreen extends StatefulWidget {
  const AskPowerScreen({super.key});

  @override
  State<AskPowerScreen> createState() => _AskPowerScreenState();
}

class _AskPowerScreenState extends State<AskPowerScreen> {
  final _meter = TextEditingController();
  final _amount = TextEditingController();
  String? _photo;
  CategoryLimit? _limit;
  String? _meterErr;
  String? _amountErr;
  String? _photoErr;

  @override
  void dispose() {
    _meter.dispose();
    _amount.dispose();
    super.dispose();
  }

  String get _meterDigits => _meter.text.replaceAll(' ', '');

  bool _validate() {
    final l = _limit;
    setState(() {
      _meterErr = Validators.kplcMeter(_meterDigits);
      _amountErr = l == null
          ? 'Limits are still loading.'
          : Validators.amount(int.tryParse(_amount.text), min: l.minAmount, max: l.maxAmount);
      _photoErr = _photo == null ? 'Add a photo so staff can check it.' : null;
    });
    return [_meterErr, _amountErr, _photoErr].every((e) => e == null);
  }

  void _review() {
    FocusScope.of(context).unfocus();
    final d = RequestDraft(HelpCategory.power)
      ..meter = _meterDigits
      ..amount = int.parse(_amount.text)
      ..photoPath = _photo;
    context.push(ReviewScreen(draft: d));
  }

  @override
  Widget build(BuildContext context) {
    return AppScaffold(
      blobs: 1,
      bottom: AppButton(
        label: 'Review',
        icon: Icons.arrow_forward_rounded,
        validate: _validate,
        onTap: _review,
      ),
      body: Loader<CategoryLimit>(
        load: () async => _limit = await loadLimit(context, HelpCategory.power),
        header: const [
          FadeUp(
            child: PageTitle(
              'Ask for power.',
              subtitle: 'KPLC prepaid tokens, sent to you by SMS.',
            ),
          ),
          SizedBox(height: 28),
        ],
        builder: (context, limit, _) => [
          FadeUp(
            index: 1,
            child: GlassTextField(
              controller: _meter,
              label: 'KPLC meter number',
              hint: '3712 3456 789',
              error: _meterErr,
              icon: Icons.electric_meter_outlined,
              keyboardType: TextInputType.number,
              inputFormatters: [
                digitsOnly,
                LengthLimitingTextInputFormatter(11),
                const _MeterFormatter(),
              ],
              onChanged: (_) => _meterErr == null ? null : setState(() => _meterErr = null),
            ),
          ),
          const SizedBox(height: 18),
          FadeUp(
            index: 2,
            child: GlassTextField(
              controller: _amount,
              label: 'Amount',
              hint: '${limit.minAmount}',
              helper: 'Between ${Fmt.ksh(limit.minAmount)} and ${Fmt.ksh(limit.maxAmount)}',
              error: _amountErr,
              keyboardType: TextInputType.number,
              inputFormatters: [digitsOnly, LengthLimitingTextInputFormatter(6)],
              prefix: const Padding(padding: EdgeInsets.only(right: 8), child: Text('KSh')),
              onChanged: (_) => _amountErr == null ? null : setState(() => _amountErr = null),
            ),
          ),
          const SizedBox(height: 18),
          FadeUp(
            index: 3,
            child: PhotoField(
              label: 'Meter or bill photo',
              path: _photo,
              error: _photoErr,
              onChanged: (p) => setState(() {
                _photo = p;
                _photoErr = null;
              }),
            ),
          ),
        ],
      ),
    );
  }
}

/// Shows an 11-digit meter as "3712 3456 789".
class _MeterFormatter extends TextInputFormatter {
  const _MeterFormatter();

  @override
  TextEditingValue formatEditUpdate(TextEditingValue oldValue, TextEditingValue newValue) {
    final text = Fmt.groups(newValue.text.replaceAll(RegExp(r'\D'), ''));
    return TextEditingValue(
      text: text,
      selection: TextSelection.collapsed(offset: text.length),
    );
  }
}
