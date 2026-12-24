import {
  BookOpenCheck,
  House,
  Package,
  ScanSearch,
  Inbox,
  UsersRound,
  Wallet,
  type LucideIcon,
} from 'lucide-react';

export const ROLES = ['admin', 'enrolment', 'fulfilment', 'audit', 'finance'] as const;
export type Role = (typeof ROLES)[number];
export type WorkingRole = Exclude<Role, 'admin'>;

export const ROLE_LABEL: Record<Role, string> = {
  admin: 'Admin',
  enrolment: 'Enrolment',
  fulfilment: 'Fulfilment',
  audit: 'Audit',
  finance: 'Finance',
};

export const ROLE_HINT: Record<Role, string> = {
  admin: 'Manages staff. Second approver for large payouts.',
  enrolment: 'Watches intake and locker stock.',
  fulfilment: 'Pays verified requests and runs lockers.',
  audit: 'Checks evidence, clears flags, reads the audit log.',
  finance: 'Approves large payouts and reads the ledger.',
};

export interface NavItem {
  path: string;
  label: string;
  icon: LucideIcon;
  /** Empty means everyone who is signed in. The server checks this again. */
  roles: readonly Role[];
}

export const NAV: readonly NavItem[] = [
  { path: '/', label: 'Home', icon: House, roles: [] },
  { path: '/requests', label: 'Requests', icon: Inbox, roles: ['fulfilment', 'audit'] },
  { path: '/payouts', label: 'Payouts', icon: Wallet, roles: ['fulfilment', 'finance', 'admin'] },
  { path: '/lockers', label: 'Lockers', icon: Package, roles: ['fulfilment', 'enrolment', 'audit'] },
  { path: '/audit', label: 'Audit', icon: ScanSearch, roles: ['audit'] },
  { path: '/ledger', label: 'Ledger', icon: BookOpenCheck, roles: ['finance', 'audit'] },
  { path: '/staff', label: 'Staff', icon: UsersRound, roles: ['admin'] },
];

export const hasRole = (held: readonly Role[], needed: readonly Role[]) =>
  needed.length === 0 || needed.some((role) => held.includes(role));

export const visibleNav = (held: readonly Role[]) => NAV.filter((item) => hasRole(held, item.roles));

/** Where a person starts after signing in. Admins start on Home. */
const LANDING: readonly (readonly [Role, string])[] = [
  ['audit', '/audit'],
  ['finance', '/payouts'],
  ['fulfilment', '/payouts'],
  ['enrolment', '/lockers'],
];

export function landingPath(held: readonly Role[]): string {
  if (held.includes('admin')) return '/';
  const hit = LANDING.find(([role, path]) => held.includes(role) && canOpen(path, held));
  return hit ? hit[1] : '/';
}

/** The roles that can open a page, for the "not available" message. */
export function rolesFor(path: string): string {
  const item = NAV.find((n) => (n.path === '/' ? path === '/' : path === n.path || path.startsWith(`${n.path}/`)));
  if (!item || item.roles.length === 0) return '';
  return item.roles.map((r) => ROLE_LABEL[r]).join(', ');
}

/** May this person open this address? /requests/123 follows /requests. */
export function canOpen(path: string, held: readonly Role[]): boolean {
  if (path === '/account') return true;
  const item = NAV.find((n) => (n.path === '/' ? path === '/' : path === n.path || path.startsWith(`${n.path}/`)));
  return item !== undefined && hasRole(held, item.roles);
}
