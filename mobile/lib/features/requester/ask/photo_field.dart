import 'dart:io';
import 'package:flutter/foundation.dart' show kIsWeb;

import 'package:image_picker/image_picker.dart';
import 'package:material_ui/material_ui.dart';

import '../../../app/theme/app_theme.dart';
import '../../../app/theme/colors.dart';
import '../../../widgets/glass.dart';
import '../../../widgets/glass_sheet.dart';
import '../../../widgets/tiles.dart';
import '../../../widgets/toast.dart';

/// Take or choose a photo of a bill or meter. Shows a preview once picked.
class PhotoField extends StatelessWidget {
  const PhotoField({
    super.key,
    required this.label,
    required this.path,
    required this.onChanged,
    this.error,
  });

  final String label;
  final String? path;
  final ValueChanged<String?> onChanged;
  final String? error;

  Future<void> _pick(BuildContext context) async {
    final source = await showGlassSheet<ImageSource>(
      context,
      builder: (ctx) => Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Text(label, style: ctx.text.headlineSmall, textAlign: TextAlign.center),
          const SizedBox(height: 20),
          GlassTile(
            icon: Icons.photo_camera_outlined,
            title: 'Take a photo',
            onTap: () => Navigator.of(ctx).pop(ImageSource.camera),
          ),
          const SizedBox(height: 10),
          GlassTile(
            icon: Icons.photo_library_outlined,
            title: 'Choose from gallery',
            onTap: () => Navigator.of(ctx).pop(ImageSource.gallery),
          ),
        ],
      ),
    );
    if (source == null) return;
    try {
      final file = await ImagePicker().pickImage(
        source: source,
        maxWidth: 1800,
        maxHeight: 1800,
        imageQuality: 80,
        requestFullMetadata: false,
      );
      if (file != null) onChanged(file.path);
    } on Exception {
      if (context.mounted) {
        showToast(context, 'Could not open the camera or gallery.', kind: ToastKind.error);
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final p = context.palette;
    final picked = path;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Padding(
          padding: const EdgeInsets.only(left: 6, bottom: 8),
          child: Text(label, style: context.text.titleSmall),
        ),
        Semantics(
          button: true,
          label: picked == null ? 'Add $label' : 'Change $label',
          excludeSemantics: true,
          child: GlassCard(
            onTap: () => _pick(context),
            padding: EdgeInsets.zero,
            radius: 24,
            child: SizedBox(
              height: 150,
              child: picked == null
                  ? Column(
                      mainAxisAlignment: MainAxisAlignment.center,
                      children: [
                        IconBubble(
                          Icons.add_a_photo_outlined,
                          size: 52,
                          iconColor: error != null ? AppColors.danger : null,
                        ),
                        const SizedBox(height: 10),
                        Text('Add a clear photo', style: context.text.titleSmall),
                      ],
                    )
                  : Stack(
                      fit: StackFit.expand,
                      children: [
                        kIsWeb ? Image.network(picked, fit: BoxFit.cover, cacheWidth: 800) : Image.file(File(picked), fit: BoxFit.cover, cacheWidth: 800),
                        Positioned(
                          right: 10,
                          top: 10,
                          child: GlassIconButton(
                            icon: Icons.close_rounded,
                            size: 36,
                            semanticLabel: 'Remove photo',
                            onTap: () => onChanged(null),
                          ),
                        ),
                        Positioned(
                          left: 10,
                          bottom: 10,
                          child: Glass(
                            radius: 16,
                            shadow: false,
                            padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 6),
                            child: Row(
                              children: [
                                const Icon(Icons.check_rounded, size: 16, color: AppColors.vivid),
                                const SizedBox(width: 4),
                                Text(
                                  'Photo added',
                                  style: context.text.labelMedium?.copyWith(color: p.text),
                                ),
                              ],
                            ),
                          ),
                        ),
                      ],
                    ),
            ),
          ),
        ),
        if (error != null)
          Padding(
            padding: const EdgeInsets.only(left: 6, top: 8),
            child: Text(error!, style: context.text.bodySmall?.copyWith(color: AppColors.danger)),
          ),
      ],
    );
  }
}

