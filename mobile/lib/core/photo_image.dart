import 'dart:io';

import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:flutter/widgets.dart';

/// Shows a picked photo on web (blob URL) and on phones (file path).
Widget photoImage(String path, {double? height}) => kIsWeb
    ? Image.network(path, height: height, fit: BoxFit.cover, cacheWidth: 800)
    : Image.file(File(path), height: height, fit: BoxFit.cover, cacheWidth: 800);
