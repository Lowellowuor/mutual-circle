import 'package:material_ui/material_ui.dart';

import '../app/app_state.dart';
import '../app/theme/colors.dart';
import '../core/api/api.dart';
import 'buttons.dart';
import 'glass.dart';
import 'skeleton.dart';

/// Friendly message with an icon and an optional action.
class MessageView extends StatelessWidget {
  const MessageView({
    super.key,
    required this.icon,
    required this.title,
    this.message,
    this.actionLabel,
    this.actionIcon,
    this.onAction,
  });

  final IconData icon;
  final String title;
  final String? message;
  final String? actionLabel;
  final IconData? actionIcon;
  final VoidCallback? onAction;

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    return Padding(
      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 32),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          Glass(radius: 40, child: SizedBox.square(dimension: 80, child: Icon(icon, size: 36))),
          const SizedBox(height: 20),
          Text(title, style: t.headlineSmall, textAlign: TextAlign.center),
          if (message != null) ...[
            const SizedBox(height: 8),
            Text(message!, style: t.bodyMedium, textAlign: TextAlign.center),
          ],
          if (actionLabel != null && onAction != null) ...[
            const SizedBox(height: 24),
            AppButton.secondary(
              label: actionLabel!,
              icon: actionIcon,
              onTap: onAction,
              expand: false,
              height: 52,
            ),
          ],
        ],
      ),
    );
  }
}

class EmptyState extends StatelessWidget {
  const EmptyState({
    super.key,
    required this.title,
    this.message,
    this.icon = Icons.inbox_outlined,
    this.actionLabel,
    this.onAction,
  });

  final String title;
  final String? message;
  final IconData icon;
  final String? actionLabel;
  final VoidCallback? onAction;

  @override
  Widget build(BuildContext context) => MessageView(
    icon: icon,
    title: title,
    message: message,
    actionLabel: actionLabel,
    actionIcon: Icons.add_rounded,
    onAction: onAction,
  );
}

/// Error view. Shows the "No internet" variant for connection problems.
class ErrorState extends StatelessWidget {
  const ErrorState({super.key, required this.error, required this.onRetry});

  final Object error;
  final VoidCallback onRetry;

  @override
  Widget build(BuildContext context) {
    final offline = error is ApiException && (error as ApiException).isOffline;
    return MessageView(
      icon: offline ? Icons.wifi_off_rounded : Icons.cloud_off_outlined,
      title: offline ? 'No internet' : 'Something went wrong',
      message: offline ? 'Check your connection and try again.' : errorText(error),
      actionLabel: 'Try again',
      actionIcon: Icons.refresh_rounded,
      onAction: onRetry,
    );
  }
}

/// Loads data and shows a skeleton, an error (with retry), an empty state
/// or the content. Content is wrapped in pull-to-refresh.
///
/// [builder] must return a list of slivers-free widgets; they are placed in
/// a scrolling column with [padding].
class Loader<T> extends StatefulWidget {
  const Loader({
    super.key,
    required this.load,
    required this.builder,
    this.skeleton,
    this.isEmpty,
    this.empty,
    this.padding = const EdgeInsets.fromLTRB(20, 8, 20, 32),
    this.header = const [],
  });

  final Future<T> Function() load;
  final List<Widget> Function(BuildContext context, T data, Future<void> Function() reload) builder;
  final Widget? skeleton;
  final bool Function(T data)? isEmpty;
  final Widget Function(BuildContext context, Future<void> Function() reload)? empty;
  final EdgeInsetsGeometry padding;

  /// Widgets shown above the content in every state (e.g. the page title).
  final List<Widget> header;

  @override
  State<Loader<T>> createState() => LoaderState<T>();
}

class LoaderState<T> extends State<Loader<T>> {
  T? _data;
  Object? _error;
  bool _loading = true;

  @override
  void initState() {
    super.initState();
    reload();
  }

  Future<void> reload() async {
    if (_data == null) setState(() => _loading = true);
    try {
      final d = await widget.load();
      if (!mounted) return;
      setState(() {
        _data = d;
        _error = null;
        _loading = false;
      });
    } catch (e) {
      if (!mounted) return;
      if (e is ApiException && e.kind == ApiErrorKind.unauthorized && e.detail == null) {
        AppScope.read(context).sessionExpired();
      }
      setState(() {
        _error = e;
        _loading = false;
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    final List<Widget> children;
    final data = _data;
    if (_loading && data == null) {
      children = [widget.skeleton ?? const SkeletonList()];
    } else if (_error != null && data == null) {
      children = [ErrorState(error: _error!, onRetry: reload)];
    } else if (data != null && (widget.isEmpty?.call(data) ?? false)) {
      children = [
        widget.empty?.call(context, reload) ?? const EmptyState(title: 'Nothing here yet'),
      ];
    } else {
      children = widget.builder(context, data as T, reload);
    }
    return RefreshIndicator(
      onRefresh: reload,
      color: AppColors.ink,
      backgroundColor: AppColors.accent,
      child: ListView(
        padding: widget.padding,
        physics: const AlwaysScrollableScrollPhysics(parent: BouncingScrollPhysics()),
        children: [...widget.header, ...children],
      ),
    );
  }
}
