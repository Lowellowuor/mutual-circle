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

/// Ask for School (fees) or Health (hospital bill). Same shape:
/// institution, reference number, amount, photo.
class AskBillScreen extends StatefulWidget {
  const AskBillScreen({super.key, required this.category})
    : assert(category == HelpCategory.school || category == HelpCategory.health);

  final HelpCategory category;

  @override
  State<AskBillScreen> createState() => _AskBillScreenState();
}

class _AskBillScreenState extends State<AskBillScreen> {
  final _name = TextEditingController();
  final _ref = TextEditingController();
  final _amount = TextEditingController();
  String? _photo;
  CategoryLimit? _limit;
  String? _nameErr;
  String? _refErr;
  String? _amountErr;
  String? _photoErr;

  bool get _school => widget.category == HelpCategory.school;
  String get _nameLabel => _school ? 'School name' : 'Hospital name';
  String get _refLabel => _school ? 'Admission number' : 'Invoice number';
  String get _photoLabel => _school ? 'Fee statement photo' : 'Bill photo';

  @override
  void dispose() {
    _name.dispose();
    _ref.dispose();
    _amount.dispose();
    super.dispose();
  }

  bool _validate() {
    final l = _limit;
    setState(() {
      _nameErr = Validators.requiredText(_name.text, label: _nameLabel);
      _refErr = Validators.reference(_ref.text, label: _refLabel);
      _amountErr = l == null
          ? 'Limits are still loading.'
          : Validators.amount(int.tryParse(_amount.text), min: l.minAmount, max: l.maxAmount);
      _photoErr = _photo == null ? 'Add a photo so staff can check it.' : null;
    });
    return [_nameErr, _refErr, _amountErr, _photoErr].every((e) => e == null);
  }

  void _review() {
    FocusScope.of(context).unfocus();
    final d = RequestDraft(widget.category)
      ..institution = _name.text.trim()
      ..reference = _ref.text.trim().toUpperCase()
      ..amount = int.parse(_amount.text)
      ..photoPath = _photo;
    context.push(ReviewScreen(draft: d));
  }

  @override
  Widget build(BuildContext context) {
    return AppScaffold(
      blobs: _school ? 2 : 3,
      bottom: AppButton(
        label: 'Review',
        icon: Icons.arrow_forward_rounded,
        validate: _validate,
        onTap: _review,
      ),
      body: Loader<CategoryLimit>(
        load: () async => _limit = await loadLimit(context, widget.category),
        header: [
          FadeUp(
            child: PageTitle(
              _school ? 'Ask for school fees.' : 'Ask for a hospital bill.',
              subtitle: 'We pay the ${_school ? 'school' : 'hospital'} directly.',
            ),
          ),
          const SizedBox(height: 28),
        ],
        builder: (context, limit, _) => [
          FadeUp(
            index: 1,
            child: GlassTextField(
              controller: _name,
              label: _nameLabel,
              hint: _school ? 'e.g. Olympic Primary School' : 'e.g. Mbagathi Hospital',
              error: _nameErr,
              icon: _school ? Icons.school_outlined : Icons.local_hospital_outlined,
              maxLength: 80,
              textCapitalization: TextCapitalization.words,
            ),
          ),
          const SizedBox(height: 16),
          FadeUp(
            index: 2,
            child: GlassTextField(
              controller: _ref,
              label: _refLabel,
              hint: _school ? 'e.g. ADM-4471' : 'e.g. INV-20931',
              error: _refErr,
              icon: Icons.tag_rounded,
              maxLength: 20,
              textCapitalization: TextCapitalization.characters,
              inputFormatters: [FilteringTextInputFormatter.allow(RegExp(r'[A-Za-z0-9/-]'))],
            ),
          ),
          const SizedBox(height: 16),
          FadeUp(
            index: 3,
            child: GlassTextField(
              controller: _amount,
              label: 'Amount',
              hint: '${limit.minAmount}',
              helper: 'Between ${Fmt.ksh(limit.minAmount)} and ${Fmt.ksh(limit.maxAmount)}',
              error: _amountErr,
              keyboardType: TextInputType.number,
              inputFormatters: [digitsOnly, LengthLimitingTextInputFormatter(7)],
              prefix: const Padding(padding: EdgeInsets.only(right: 8), child: Text('KSh')),
            ),
          ),
          const SizedBox(height: 16),
          FadeUp(
            index: 4,
            child: PhotoField(
              label: _photoLabel,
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
