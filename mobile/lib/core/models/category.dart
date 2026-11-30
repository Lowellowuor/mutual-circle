import 'package:material_ui/material_ui.dart';

/// The four things the circle pays for.
enum HelpCategory {
  food('Food', 'Food and hygiene bundles', Icons.shopping_basket_outlined, 'swap_bundle'),
  power('Power', 'KPLC electricity tokens', Icons.bolt_outlined, 'utility'),
  school('School', 'School fees', Icons.school_outlined, 'school_fee'),
  health('Health', 'Hospital bills', Icons.local_hospital_outlined, 'hospital_invoice');

  const HelpCategory(this.label, this.blurb, this.icon, this.apiName);

  final String label;
  final String blurb;
  final IconData icon;

  /// Name used by the backend (`requests.category` / `ledger_entries.category`).
  final String apiName;

  static HelpCategory? fromApi(String? v) {
    switch (v) {
      case 'swap_bundle' || 'swap' || 'food' || 'hygiene':
        return HelpCategory.food;
      case 'utility' || 'power':
        return HelpCategory.power;
      case 'school_fee' || 'school':
        return HelpCategory.school;
      case 'hospital_invoice' || 'health':
        return HelpCategory.health;
    }
    return null;
  }
}

/// Where a donor's gift goes.
@immutable
class GiveTarget {
  const GiveTarget.anywhere() : category = null, campaignId = null, campaignTitle = null;
  const GiveTarget.category(HelpCategory this.category) : campaignId = null, campaignTitle = null;
  const GiveTarget.campaign(String this.campaignId, String this.campaignTitle) : category = null;

  final HelpCategory? category;
  final String? campaignId;
  final String? campaignTitle;

  bool get isAnywhere => category == null && campaignId == null;
  bool get isCampaign => campaignId != null;

  String get label {
    if (category != null) return category!.label;
    if (campaignTitle != null) return campaignTitle!;
    return 'Anywhere in the circle';
  }

  IconData get icon {
    if (category != null) return category!.icon;
    if (campaignId != null) return Icons.flag_outlined;
    return Icons.all_inclusive_rounded;
  }

  @override
  bool operator ==(Object other) =>
      other is GiveTarget && other.category == category && other.campaignId == campaignId;

  @override
  int get hashCode => Object.hash(category, campaignId);
}
