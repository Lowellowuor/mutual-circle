import 'package:material_ui/material_ui.dart';

import '../models/category.dart';
import '../models/giving.dart';
import '../models/help_request.dart';
import '../models/stats.dart';

/// Sample data for demo mode. Nicknames only; no real people.
abstract final class MockData {
  static const demoCode = '246810';

  static const nairobiAreas = [
    'Kibera',
    'Mathare',
    'Kawangware',
    'Kayole',
    'Embakasi',
    'Dandora',
    'Mukuru',
    'Githurai',
    'Kangemi',
    'Eastleigh',
    'Kasarani',
    'Other',
  ];

  static const lockers = [
    Locker(
      id: 'lk-kencom',
      name: 'Chui Locker Kencom',
      area: 'CBD',
      address: 'Kencom House, Moi Avenue',
      hours: 'Open 6am to 10pm',
    ),
    Locker(
      id: 'lk-kibera',
      name: 'Chui Locker Kibera Drive',
      area: 'Kibera',
      address: 'Kibera Drive, next to the chief\'s camp',
      hours: 'Open 6am to 9pm',
    ),
    Locker(
      id: 'lk-eastleigh',
      name: 'Chui Locker Eastleigh',
      area: 'Eastleigh',
      address: '1st Avenue, near Section 3 stage',
      hours: 'Open 24 hours',
    ),
    Locker(
      id: 'lk-kayole',
      name: 'Chui Locker Kayole',
      area: 'Kayole',
      address: 'Kayole Junction mall, ground floor',
      hours: 'Open 7am to 9pm',
    ),
  ];

  static const helplines = [
    Helpline(
      name: 'Emergency services',
      number: '999',
      description: 'Police, fire and ambulance. Free.',
      crisis: true,
    ),
    Helpline(
      name: 'Kenya Red Cross',
      number: '1199',
      description: 'Emergencies and free counselling, 24 hours.',
      crisis: true,
    ),
    Helpline(
      name: 'Befrienders Kenya',
      number: '+254722178177',
      description: 'Someone to talk to if you feel low or unsafe.',
      crisis: true,
    ),
    Helpline(
      name: 'Niskize',
      number: '0900620800',
      description: 'Mental health support and counselling, 24 hours.',
      crisis: true,
    ),
    Helpline(
      name: 'Gender violence helpline',
      number: '1195',
      description: 'Free, confidential, 24 hours.',
    ),
    Helpline(
      name: 'Childline Kenya',
      number: '116',
      description: 'For children and anyone worried about a child. Free.',
    ),
  ];

  static const limits = [
    CategoryLimit(
      category: HelpCategory.food,
      minAmount: 0,
      maxAmount: 0,
      frequency: 'Once a week',
      remaining: 1,
    ),
    CategoryLimit(
      category: HelpCategory.power,
      minAmount: 100,
      maxAmount: 2000,
      frequency: 'Twice a month',
      remaining: 1,
    ),
    CategoryLimit(
      category: HelpCategory.school,
      minAmount: 500,
      maxAmount: 20000,
      frequency: 'Once a term',
      remaining: 1,
    ),
    CategoryLimit(
      category: HelpCategory.health,
      minAmount: 500,
      maxAmount: 15000,
      frequency: 'Once a month',
      remaining: 1,
    ),
  ];

  static List<Campaign> campaigns() => const [
    Campaign(
      id: 'cmp-term1',
      title: 'Back to school, Term 1',
      goalText: 'Fees for 40 students in Mathare and Kibera.',
      category: HelpCategory.school,
      target: 600000,
      pooled: 418500,
      targetCount: 40,
      coveredCount: 27,
      daysRemaining: 12,
    ),
    Campaign(
      id: 'cmp-lights',
      title: 'Lights on in Kayole',
      goalText: 'Power tokens for 120 homes through December.',
      category: HelpCategory.power,
      target: 180000,
      pooled: 71200,
      targetCount: 120,
      coveredCount: 46,
      daysRemaining: 26,
    ),
    Campaign(
      id: 'cmp-festive',
      title: 'Festive food bundles',
      goalText: 'A full food bundle for 300 families.',
      category: HelpCategory.food,
      target: 750000,
      pooled: 301000,
      targetCount: 300,
      coveredCount: 118,
      daysRemaining: 31,
    ),
    Campaign(
      id: 'cmp-clinic',
      title: 'Maternity bills',
      goalText: 'Clearing maternity bills so mothers can go home.',
      category: HelpCategory.health,
      target: 400000,
      pooled: 400000,
      targetCount: 25,
      coveredCount: 25,
      daysRemaining: 0,
      closed: true,
    ),
  ];

  static List<Receipt> receipts(DateTime now) => [
    Receipt(
      id: 'rc-1',
      reference: 'MC-7F3K2Q',
      amount: 1000,
      target: const GiveTarget.category(HelpCategory.food),
      createdAt: now.subtract(const Duration(days: 3)),
      status: PaymentStatus.paid,
      monthly: true,
    ),
    Receipt(
      id: 'rc-2',
      reference: 'MC-2B8LMA',
      amount: 2500,
      target: const GiveTarget.campaign('cmp-term1', 'Back to school, Term 1'),
      createdAt: now.subtract(const Duration(days: 19)),
      status: PaymentStatus.paid,
    ),
    Receipt(
      id: 'rc-3',
      reference: 'MC-9QW1ZD',
      amount: 1000,
      target: const GiveTarget.category(HelpCategory.food),
      createdAt: now.subtract(const Duration(days: 33)),
      status: PaymentStatus.paid,
      monthly: true,
    ),
    Receipt(
      id: 'rc-4',
      reference: 'MC-4HX7PN',
      amount: 500,
      target: const GiveTarget.anywhere(),
      createdAt: now.subtract(const Duration(days: 41)),
      status: PaymentStatus.failed,
    ),
    Receipt(
      id: 'rc-5',
      reference: 'MC-6TR3VB',
      amount: 5000,
      target: const GiveTarget.category(HelpCategory.health),
      createdAt: now.subtract(const Duration(days: 72)),
      status: PaymentStatus.paid,
    ),
  ];

  static List<Pledge> pledges(DateTime now) => [
    Pledge(
      id: 'pl-1',
      type: PledgeType.goods,
      description: '20 school uniforms, sizes 8 to 12',
      locality: 'Mathare',
      status: PledgeStatus.awaitingMatch,
      createdAt: now.subtract(const Duration(days: 6)),
      maxValue: 16000,
    ),
    Pledge(
      id: 'pl-2',
      type: PledgeType.serviceCredit,
      description: 'Two free clinic check-ups a month',
      locality: 'Kawangware',
      status: PledgeStatus.matched,
      createdAt: now.subtract(const Duration(days: 24)),
    ),
  ];

  static List<LedgerEntry> ledger(DateTime now) {
    const hashes = [
      'a91f0c7e22d4',
      '5be8c01f93aa',
      'e07d42b9c1f6',
      '3c6a8f0e51d2',
      'f2b91d7a04ce',
      '81d0e6c3b7a9',
      '0fa4c2e9d813',
      'c7e3b5a1906f',
      '6d29f8e0a3b4',
      'b40c71e5d2fa',
      '19e8a6d3c0b7',
      'd5f2047ab9e1',
      '7a03c9e1f6d8',
      '2e6b8d4f0a1c',
    ];
    const amounts = [
      1850,
      500,
      12000,
      2500,
      1000,
      3400,
      750,
      9800,
      1200,
      2000,
      600,
      15000,
      1500,
      4300,
    ];
    const cats = [
      HelpCategory.power,
      HelpCategory.food,
      HelpCategory.school,
      HelpCategory.food,
      HelpCategory.power,
      HelpCategory.health,
      HelpCategory.food,
      HelpCategory.school,
      HelpCategory.power,
      HelpCategory.food,
      HelpCategory.power,
      HelpCategory.health,
      HelpCategory.food,
      HelpCategory.school,
    ];
    return [
      for (var i = 0; i < hashes.length; i++)
        LedgerEntry(
          id: 'le-$i',
          amount: amounts[i],
          category: cats[i],
          createdAt: now.subtract(Duration(minutes: 7 + i * 83)),
          hashPrefix: hashes[i],
          nickname: i == 3 ? 'Kijani' : null,
        ),
    ];
  }

  static const week = CircleWeek(
    given: 284650,
    familiesHelped: 163,
    tokensSent: 58,
    bundlesCollected: 91,
  );

  static List<ImpactBadge> badges(int total) => [
    ImpactBadge(
      title: 'First gift',
      description: 'You joined the circle.',
      icon: Icons.auto_awesome_outlined,
      earned: total > 0,
    ),
    const ImpactBadge(
      title: 'Monthly giver',
      description: 'Three months in a row.',
      icon: Icons.autorenew_rounded,
      earned: true,
    ),
    const ImpactBadge(
      title: 'School friend',
      description: 'Helped a student stay in class.',
      icon: Icons.school_outlined,
      earned: true,
    ),
    ImpactBadge(
      title: 'Circle keeper',
      description: 'KSh 25,000 given in total.',
      icon: Icons.verified_outlined,
      earned: total >= 25000,
    ),
  ];

  static RecognitionLevel level(int total) {
    const steps = [(0, 'Seed'), (5000, 'Sprout'), (15000, 'Grove'), (50000, 'Forest')];
    var i = 0;
    while (i + 1 < steps.length && total >= steps[i + 1].$1) {
      i++;
    }
    if (i == steps.length - 1) {
      return RecognitionLevel(name: steps[i].$2, next: null, progress: 1, toNext: 0);
    }
    final lo = steps[i].$1;
    final hi = steps[i + 1].$1;
    return RecognitionLevel(
      name: steps[i].$2,
      next: steps[i + 1].$2,
      progress: (total - lo) / (hi - lo),
      toNext: hi - total,
    );
  }
}
