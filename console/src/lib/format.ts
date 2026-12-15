const kes = new Intl.NumberFormat('en-KE', { maximumFractionDigits: 2 });

/** Amounts are stored in KES cents. */
export const money = (cents: number | null | undefined) =>
  cents === null || cents === undefined ? '–' : `KES ${kes.format(cents / 100)}`;

const dateTime = new Intl.DateTimeFormat('en-GB', {
  day: 'numeric',
  month: 'short',
  year: 'numeric',
  hour: '2-digit',
  minute: '2-digit',
});
const dateOnly = new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short', year: 'numeric' });

export const when = (iso: string | null | undefined) => (iso ? dateTime.format(new Date(iso)) : '–');
export const day = (iso: string | null | undefined) => (iso ? dateOnly.format(new Date(iso)) : '–');

export function ago(iso: string, now = Date.now()): string {
  const minutes = Math.round((now - new Date(iso).getTime()) / 60_000);
  if (minutes < 1) return 'just now';
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours} h ago`;
  const days = Math.round(hours / 24);
  return days < 14 ? `${days} day${days === 1 ? '' : 's'} ago` : day(iso);
}

export const words = (value: string) => {
  const text = value.replaceAll('_', ' ');
  return text.charAt(0).toUpperCase() + text.slice(1);
};

const CATEGORY: Record<string, string> = {
  utility: 'Electricity',
  school_fee: 'School fees',
  hospital_invoice: 'Hospital bill',
  swap_bundle: 'Food bundle',
};
export const category = (value: string) => CATEGORY[value] ?? words(value);

const STATUS: Record<string, string> = {
  pending_evidence: 'Waiting for photo',
  pending_check: 'To check',
  verified: 'Verified',
  submitted_to_partner: 'Paid to partner',
  disbursing: 'Transfer in progress',
  voucher_issued: 'Voucher issued',
};
export const status = (value: string) => STATUS[value] ?? words(value);

const METHOD: Record<string, string> = {
  settlement: 'Direct payment',
  transfer: 'Paystack transfer',
  kplc_token: 'KPLC token',
  voucher: 'Voucher',
};
export const method = (value: string | null) => METHOD[value ?? 'settlement'] ?? words(value ?? '');

export const shortId = (id: string) => id.slice(0, 8).toUpperCase();

const UUID = /[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}/g;
/** The audit log names things by full id. Show the short form people see elsewhere. */
export const shortenIds = (text: string) => text.replace(UUID, shortId);

export function device(userAgent: string | null): string {
  if (!userAgent) return 'Unknown device';
  const browser =
    /Edg\//.test(userAgent) ? 'Edge'
    : /Firefox\//.test(userAgent) ? 'Firefox'
    : /Chrome\//.test(userAgent) ? 'Chrome'
    : /Safari\//.test(userAgent) ? 'Safari'
    : 'Browser';
  const system =
    /Android/.test(userAgent) ? 'Android'
    : /iPhone|iPad/.test(userAgent) ? 'iOS'
    : /Windows/.test(userAgent) ? 'Windows'
    : /Mac OS/.test(userAgent) ? 'macOS'
    : /Linux/.test(userAgent) ? 'Linux'
    : '';
  return system ? `${browser} on ${system}` : browser;
}
