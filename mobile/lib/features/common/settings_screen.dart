import 'package:material_ui/material_ui.dart';

import '../../app/app_state.dart';
import '../../app/routes.dart';
import '../../app/theme/app_theme.dart';
import '../../app/theme/colors.dart';
import '../../core/haptics.dart';
import '../../widgets/app_scaffold.dart';
import '../../widgets/glass.dart';
import '../../widgets/motion.dart';
import '../../widgets/tiles.dart';
import 'help_screen.dart';
import 'privacy_screen.dart';
import 'sign_out.dart';

class SettingsScreen extends StatelessWidget {
  const SettingsScreen({super.key});

  @override
  Widget build(BuildContext context) {
    final app = AppScope.of(context);
    return AppScaffold(
      blobs: 1,
      body: ListView(
        padding: pagePadding,
        children: [
          const FadeUp(child: PageTitle('Settings.')),
          const FadeUp(index: 1, child: SectionLabel('Appearance')),
          FadeUp(
            index: 2,
            child: _ThemePicker(value: app.themeMode, onChanged: app.setThemeMode),
          ),
          const FadeUp(index: 3, child: SectionLabel('Notifications')),
          FadeUp(
            index: 4,
            child: SwitchTile(
              title: 'Notifications',
              subtitle: 'Updates about your gifts and requests',
              icon: Icons.notifications_none_rounded,
              value: app.notificationsOn,
              onChanged: app.setNotificationsOn,
            ),
          ),
          const FadeUp(index: 5, child: SectionLabel('About')),
          FadeUp(
            index: 6,
            child: GlassTile(
              icon: Icons.help_outline_rounded,
              title: 'Help & FAQ',
              onTap: () => context.push(const HelpScreen()),
            ),
          ),
          const SizedBox(height: 10),
          FadeUp(
            index: 7,
            child: GlassTile(
              icon: Icons.shield_outlined,
              title: 'Privacy & terms',
              onTap: () => context.push(const PrivacyScreen()),
            ),
          ),
          if (app.signedIn) ...[
            const FadeUp(index: 8, child: SectionLabel('Account')),
            FadeUp(
              index: 9,
              child: GlassTile(
                icon: Icons.logout_rounded,
                title: 'Sign out',
                chevron: false,
                onTap: () => confirmSignOut(context),
              ),
            ),
            const SizedBox(height: 10),
            FadeUp(
              index: 10,
              child: GlassTile(
                icon: Icons.delete_outline_rounded,
                title: 'Delete account',
                danger: true,
                chevron: false,
                onTap: () => confirmDeleteAccount(context),
              ),
            ),
          ],
          const SizedBox(height: 28),
          Center(
            child: Text(
              app.api.isDemo ? 'Mutual Circle 1.0 · Demo mode' : 'Mutual Circle 1.0',
              style: context.text.labelSmall,
            ),
          ),
        ],
      ),
    );
  }
}

/// Light / Dark / System segmented control.
class _ThemePicker extends StatelessWidget {
  const _ThemePicker({required this.value, required this.onChanged});

  final ThemeMode value;
  final ValueChanged<ThemeMode> onChanged;

  static const _options = [
    (ThemeMode.light, 'Light', Icons.light_mode_outlined),
    (ThemeMode.dark, 'Dark', Icons.dark_mode_outlined),
    (ThemeMode.system, 'System', Icons.phone_iphone_rounded),
  ];

  @override
  Widget build(BuildContext context) {
    final index = _options.indexWhere((o) => o.$1 == value);
    return Glass(
      radius: 30,
      padding: const EdgeInsets.all(6),
      child: SizedBox(
        height: 72,
        child: LayoutBuilder(
          builder: (context, c) {
            final w = c.maxWidth / _options.length;
            return Stack(
              children: [
                AnimatedPositioned(
                  duration: const Duration(milliseconds: 380),
                  curve: Curves.easeOutBack,
                  left: w * index,
                  top: 0,
                  bottom: 0,
                  width: w,
                  child: DecoratedBox(
                    decoration: BoxDecoration(
                      color: AppColors.accent,
                      borderRadius: BorderRadius.circular(24),
                    ),
                  ),
                ),
                Row(
                  children: [
                    for (final (mode, label, icon) in _options)
                      Expanded(
                        child: Semantics(
                          button: true,
                          selected: mode == value,
                          label: label,
                          excludeSemantics: true,
                          child: GestureDetector(
                            behavior: HitTestBehavior.opaque,
                            onTap: () {
                              Haptic.select();
                              onChanged(mode);
                            },
                            child: Column(
                              mainAxisAlignment: MainAxisAlignment.center,
                              children: [
                                Icon(
                                  icon,
                                  color: mode == value ? AppColors.ink : context.palette.text,
                                ),
                                const SizedBox(height: 4),
                                Text(
                                  label,
                                  style: context.text.labelMedium?.copyWith(
                                    color: mode == value ? AppColors.ink : context.palette.text,
                                  ),
                                ),
                              ],
                            ),
                          ),
                        ),
                      ),
                  ],
                ),
              ],
            );
          },
        ),
      ),
    );
  }
}
