import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';

import '../../../app/app_state.dart';
import '../../../app/routes.dart';
import '../../../core/models/giving.dart';
import '../../../core/validation/validators.dart';
import '../../../widgets/app_scaffold.dart';
import '../../../widgets/buttons.dart';
import '../../../widgets/fields.dart';
import '../../../widgets/motion.dart';
import '../../../widgets/tiles.dart';

class PledgeCreateScreen extends StatefulWidget {
  const PledgeCreateScreen({super.key});

  @override
  State<PledgeCreateScreen> createState() => _PledgeCreateScreenState();
}

class _PledgeCreateScreenState extends State<PledgeCreateScreen> {
  PledgeType _type = PledgeType.goods;
  final _desc = TextEditingController();
  final _area = TextEditingController();
  final _value = TextEditingController();
  String? _descErr;
  String? _areaErr;
  String? _valueErr;

  @override
  void dispose() {
    _desc.dispose();
    _area.dispose();
    _value.dispose();
    super.dispose();
  }

  int? get _max => int.tryParse(_value.text);

  bool _validate() {
    setState(() {
      _descErr = Validators.requiredText(_desc.text, label: 'Description', max: 200);
      _areaErr = Validators.requiredText(_area.text, label: 'Area', max: 100);
      _valueErr = _value.text.isEmpty ? null : Validators.amount(_max, min: 100, max: 1000000);
    });
    return _descErr == null && _areaErr == null && _valueErr == null;
  }

  Future<bool> _save() async {
    FocusScope.of(context).unfocus();
    await context.api.createPledge(
      type: _type,
      description: _desc.text.trim(),
      locality: _area.text.trim(),
      maxValue: _max,
    );
    return true;
  }

  @override
  Widget build(BuildContext context) {
    return AppScaffold(
      blobs: 0,
      bottom: AppButton(
        label: 'Create pledge',
        icon: Icons.check_rounded,
        validate: _validate,
        onAsync: _save,
        onDone: () => context.back(true),
      ),
      body: ListView(
        padding: pagePadding,
        children: [
          const FadeUp(child: PageTitle('New pledge.')),
          const SizedBox(height: 24),
          for (final (i, t) in PledgeType.values.indexed) ...[
            FadeUp(
              index: i + 1,
              child: ChoiceCard(
                title: t.label,
                subtitle: t == PledgeType.goods
                    ? 'Things like uniforms or food'
                    : 'Your time or a service',
                icon: t.icon,
                selected: _type == t,
                onTap: () => setState(() => _type = t),
              ),
            ),
            const SizedBox(height: 12),
          ],
          const SizedBox(height: 8),
          FadeUp(
            index: 3,
            child: GlassTextField(
              controller: _desc,
              label: 'What you offer',
              hint: 'e.g. 10 school uniforms',
              error: _descErr,
              maxLength: 200,
              maxLines: 3,
              textCapitalization: TextCapitalization.sentences,
            ),
          ),
          const SizedBox(height: 16),
          FadeUp(
            index: 4,
            child: GlassTextField(
              controller: _area,
              label: 'Area',
              hint: 'e.g. Mathare',
              error: _areaErr,
              icon: Icons.place_outlined,
              maxLength: 100,
              textCapitalization: TextCapitalization.words,
            ),
          ),
          const SizedBox(height: 16),
          FadeUp(
            index: 5,
            child: GlassTextField(
              controller: _value,
              label: 'Value (optional)',
              hint: 'KSh',
              error: _valueErr,
              icon: Icons.payments_outlined,
              keyboardType: TextInputType.number,
              inputFormatters: [digitsOnly, LengthLimitingTextInputFormatter(7)],
            ),
          ),
        ],
      ),
    );
  }
}
