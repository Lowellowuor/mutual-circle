import 'dart:async';

import 'package:material_ui/material_ui.dart';

import '../../../app/theme/colors.dart';
import '../../../core/format/format.dart';
import '../../../widgets/tiles.dart';

/// Rebuilds every second with the time left until [until].
class Countdown extends StatefulWidget {
  const Countdown({super.key, required this.until, required this.builder});

  final DateTime until;
  final Widget Function(BuildContext context, Duration left) builder;

  @override
  State<Countdown> createState() => _CountdownState();
}

class _CountdownState extends State<Countdown> {
  Timer? _t;

  @override
  void initState() {
    super.initState();
    _t = Timer.periodic(const Duration(seconds: 1), (_) {
      if (mounted) setState(() {});
    });
  }

  @override
  void dispose() {
    _t?.cancel();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) =>
      widget.builder(context, widget.until.difference(DateTime.now()));
}

class CountdownPill extends StatelessWidget {
  const CountdownPill({super.key, required this.until});

  final DateTime until;

  @override
  Widget build(BuildContext context) => Countdown(
    until: until,
    builder: (_, left) => StatusPill(
      label: Fmt.countdown(left),
      icon: Icons.schedule_rounded,
      color: left.inHours < 6 ? AppColors.warning : null,
    ),
  );
}
