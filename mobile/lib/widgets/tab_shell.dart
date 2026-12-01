import 'package:material_ui/material_ui.dart';

import '../app/theme/colors.dart';
import 'background_blobs.dart';
import 'glass_navbar.dart';

/// Tab pages with the floating glass navbar. Pages keep their state.
class TabShell extends StatefulWidget {
  const TabShell({super.key, required this.items, required this.pages});

  final List<NavItem> items;
  final List<Widget> pages;

  @override
  State<TabShell> createState() => TabShellState();
}

class TabShellState extends State<TabShell> with SingleTickerProviderStateMixin {
  int _index = 0;
  late final _fade = AnimationController(
    vsync: this,
    duration: const Duration(milliseconds: 280),
    value: 1,
  );
  late final _curve = CurvedAnimation(parent: _fade, curve: Curves.easeOutCubic);

  int get index => _index;

  void go(int i) {
    if (i == _index) return;
    setState(() => _index = i);
    _fade.forward(from: 0);
  }

  @override
  void dispose() {
    _curve.dispose();
    _fade.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final p = Palette.of(context);
    return PopScope(
      canPop: _index == 0,
      onPopInvokedWithResult: (didPop, _) {
        if (!didPop) go(0);
      },
      child: Scaffold(
        backgroundColor: p.background,
        extendBody: true,
        body: Stack(
          children: [
            Positioned.fill(child: BackgroundBlobs(variant: _index)),
            Positioned.fill(
              child: _TabScope(
                state: this,
                child: FadeTransition(
                  opacity: _curve,
                  child: SlideTransition(
                    position: Tween(
                      begin: const Offset(0, 0.015),
                      end: Offset.zero,
                    ).animate(_curve),
                    child: IndexedStack(
                      index: _index,
                      children: [
                        for (var i = 0; i < widget.pages.length; i++)
                          TickerMode(enabled: i == _index, child: widget.pages[i]),
                      ],
                    ),
                  ),
                ),
              ),
            ),
            Positioned(
              left: 0,
              right: 0,
              bottom: 0,
              child: GlassNavBar(items: widget.items, index: _index, onChanged: go),
            ),
          ],
        ),
      ),
    );
  }
}

class _TabScope extends InheritedWidget {
  const _TabScope({required this.state, required super.child});

  final TabShellState state;

  @override
  bool updateShouldNotify(_TabScope old) => false;
}

/// Switches the tab of the nearest [TabShell].
void goToTab(BuildContext context, int index) =>
    context.getInheritedWidgetOfExactType<_TabScope>()?.state.go(index);

/// Scrolling page used inside a tab: safe-area top, navbar clearance bottom.
class TabPage extends StatelessWidget {
  const TabPage({super.key, required this.children});

  final List<Widget> children;

  @override
  Widget build(BuildContext context) {
    return ListView(padding: tabPadding(context), children: children);
  }
}

EdgeInsets tabPadding(BuildContext context) => EdgeInsets.fromLTRB(
  20,
  MediaQuery.paddingOf(context).top + 16,
  20,
  GlassNavBar.clearance(context),
);
