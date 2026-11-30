import 'package:material_ui/material_ui.dart';

import '../app/theme/colors.dart';
import 'background_blobs.dart';
import 'glass.dart';

/// Standard screen: green blobs behind, a slim top bar with a glass back
/// button, the body, and an optional pinned bottom action.
class AppScaffold extends StatelessWidget {
  const AppScaffold({
    super.key,
    required this.body,
    this.bottom,
    this.actions = const [],
    this.blobs = 0,
    this.showBack,
    this.onBack,
    this.topTitle,
    this.closeIcon = false,
  });

  final Widget body;

  /// Pinned at the bottom, above the keyboard (usually the main button).
  final Widget? bottom;
  final List<Widget> actions;
  final int blobs;

  /// Defaults to whether the route can pop.
  final bool? showBack;
  final VoidCallback? onBack;

  /// Small centred title in the top bar.
  final String? topTitle;
  final bool closeIcon;

  @override
  Widget build(BuildContext context) {
    final p = Palette.of(context);
    final canPop = showBack ?? (ModalRoute.of(context)?.canPop ?? false);
    final hasBar = canPop || actions.isNotEmpty || topTitle != null;
    return Scaffold(
      backgroundColor: p.background,
      resizeToAvoidBottomInset: true,
      body: Stack(
        children: [
          Positioned.fill(child: BackgroundBlobs(variant: blobs)),
          SafeArea(
            bottom: false,
            child: Column(
              children: [
                if (hasBar)
                  Padding(
                    padding: const EdgeInsets.fromLTRB(16, 8, 16, 4),
                    child: SizedBox(
                      height: 48,
                      child: Row(
                        children: [
                          if (canPop)
                            GlassIconButton(
                              icon: closeIcon
                                  ? Icons.close_rounded
                                  : Icons.arrow_back_ios_new_rounded,
                              semanticLabel: closeIcon ? 'Close' : 'Back',
                              size: 44,
                              onTap: onBack ?? () => Navigator.of(context).maybePop(),
                            ),
                          Expanded(
                            child: topTitle == null
                                ? const SizedBox()
                                : Text(
                                    topTitle!,
                                    textAlign: TextAlign.center,
                                    style: Theme.of(context).textTheme.titleMedium,
                                  ),
                          ),
                          ...actions.expand((a) => [const SizedBox(width: 8), a]),
                          if (canPop && actions.isEmpty) const SizedBox(width: 44),
                        ],
                      ),
                    ),
                  ),
                Expanded(child: body),
                if (bottom != null)
                  Padding(
                    padding: EdgeInsets.fromLTRB(
                      20,
                      12,
                      20,
                      16 + MediaQuery.paddingOf(context).bottom,
                    ),
                    child: bottom,
                  ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}

/// Big confident page title with an optional short line under it.
class PageTitle extends StatelessWidget {
  const PageTitle(this.title, {super.key, this.subtitle, this.size = PageTitleSize.large});

  final String title;
  final String? subtitle;
  final PageTitleSize size;

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final style = switch (size) {
      PageTitleSize.huge => t.displayLarge,
      PageTitleSize.large => t.displayMedium,
      PageTitleSize.medium => t.displaySmall,
    };
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Semantics(header: true, child: Text(title, style: style)),
        if (subtitle != null) ...[
          const SizedBox(height: 10),
          Text(subtitle!, style: t.bodyLarge?.copyWith(color: Palette.of(context).muted)),
        ],
      ],
    );
  }
}

enum PageTitleSize { huge, large, medium }

/// Small uppercase-free section label.
class SectionLabel extends StatelessWidget {
  const SectionLabel(this.text, {super.key, this.trailing});

  final String text;
  final Widget? trailing;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.fromLTRB(4, 24, 4, 12),
      child: Row(
        children: [
          Expanded(
            child: Semantics(
              header: true,
              child: Text(text, style: Theme.of(context).textTheme.titleLarge),
            ),
          ),
          ?trailing,
        ],
      ),
    );
  }
}

/// Standard horizontal page padding for scrolling bodies.
const pagePadding = EdgeInsets.fromLTRB(20, 8, 20, 32);
