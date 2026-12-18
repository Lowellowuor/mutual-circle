const BASE = (import.meta.env.VITE_API_URL as string | undefined) ??  'http://127.0.0.1:8000';

function genIdempotencyKey(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID();
  }
  return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, (c) => {
    const r = (Math.random() * 16) | 0;
    const v = c === 'x' ? r : (r & 0x3) | 0x8;
    return v.toString(16);
  });
}

type SessionExpiredHandler = () => void;
let onSessionExpired: SessionExpiredHandler | null = null;
let onDonorSessionExpired: SessionExpiredHandler | null = null;
export function setSessionExpiredHandler(handler: SessionExpiredHandler | null): void {
  onSessionExpired = handler;
}
export function setDonorSessionExpiredHandler(handler: SessionExpiredHandler | null): void {
  onDonorSessionExpired = handler;
}

function handleUnauthorized(path: string): void {
  const isDonorEndpoint =
    path === '/donations' || path.startsWith('/donations/') ||
    path === '/pledges' || path.startsWith('/pledges/') ||
    path.startsWith('/payments/verify/') ||
    path === '/stats/donated';
  if (isDonorEndpoint) {
    onDonorSessionExpired?.();
    return;
  }
  if (!path.startsWith('/donor-auth/')) onSessionExpired?.();
}

let backendKnownDown = false;
let backendDownAt = 0;
const BACKEND_DOWN_TTL_MS = 30_000;  // retry after 30s

function isBackendDown(): boolean {
  if (!backendKnownDown) return false;
  if (Date.now() - backendDownAt > BACKEND_DOWN_TTL_MS) {
    backendKnownDown = false;
    backendDownAt = 0;
    notifyBackendState(false);
    return false;
  }
  return true;
}

function markBackendDown(): void {
  if (!backendKnownDown) {
    backendKnownDown = true;
    backendDownAt = Date.now();
    notifyBackendState(true);
  }
}


type BackendStateListener = (down: boolean) => void;
const backendStateListeners: BackendStateListener[] = [];

export function subscribeBackendState(listener: BackendStateListener): () => void {
  backendStateListeners.push(listener);
  return () => {
    const i = backendStateListeners.indexOf(listener);
    if (i >= 0) backendStateListeners.splice(i, 1);
  };
}

function notifyBackendState(down: boolean): void {
  for (const l of backendStateListeners) {
    try { l(down); } catch {   }
  }
}

async function call<T>(path: string, init?: RequestInit): Promise<T | null> {
  if (isBackendDown()) {
    console.warn(`[api] Skipping ${init?.method ??  'GET'} ${path} - backend down, will retry in 30s`);
    return null;
  }
  try {
    const res = await fetch(`${BASE}${path}`, {
      ...init,
      headers: { 'Content-Type': 'application/json', ...(init?.headers ??  {}) },
    });
    if (res.status === 401) {
      handleUnauthorized(path);
      console.warn(`[api] 401 on ${init?.method ??  'GET'} ${path} - session expired`);
      return null;
    }
    if (!res.ok) {
      const body = await res.text().catch(() => '');
      if (res.status >= 500) {
        markBackendDown();
      }
      console.error(`[api] ${res.status} ${init?.method ??  'GET'} ${path}: ${body.slice(0, 300)}`);
      return null;
    }
    return (await res.json()) as T;
  } catch (e) {
    markBackendDown();
    console.error(`[api] Network error on ${init?.method ??  'GET'} ${path}:`, e);
    return null;
  }
}

export function isBackendActive(): boolean {
  return !isBackendDown();
}

export function resetBackendProbe(): void {
  if (backendKnownDown) {
    backendDownAt = 0;
    backendKnownDown = false;
    notifyBackendState(false);
  }
}

export const issueToken = (phone: string) =>
  call<{ token: string }>('/tokens', { method: 'POST', body: JSON.stringify({ phone }) });

export const createSwapRequest = (token: string, bundleCategory: string, lockerLocation: string) =>
  call<{ id: string; tier: number; status: string; bundle_category: string; locker_location: string; pin: string; qr_payload: string; created_at: string }>(
    '/requests/swap',
    { method: 'POST', headers: { 'X-Token': token, 'Idempotency-Key': genIdempotencyKey() }, body: JSON.stringify({ bundle_category: bundleCategory, locker_location: lockerLocation }) },
  );

export const createPoolRequest = (token: string, category: string, hashedObjectId: string, amountPence: number) =>
  call<{ id: string; tier: number; status: string; hashed_object_id: string; amount_pence: number; created_at: string }>(
    '/requests/pool',
    { method: 'POST', headers: { 'X-Token': token, 'Idempotency-Key': genIdempotencyKey() }, body: JSON.stringify({ category, hashed_object_id: hashedObjectId, amount_pence: amountPence }) },
  );

export const listMyRequests = (token: string) =>
  call<{ requests: any[] }>('/requests/mine', { headers: { 'X-Token': token } });

export const withdrawRequest = (token: string, requestId: string) =>
  call<{ id: string; status: string }>(`/requests/${requestId}/withdraw`, { method: 'POST', headers: { 'X-Token': token } });

export const collectByPin = (token: string, pin: string) =>
  call<{ id: string; status: string }>('/requests/collect', { method: 'POST', headers: { 'X-Token': token }, body: JSON.stringify({ pin }) });

export const collectSwap = (token: string, requestId: string, pin: string) =>
  call<{ id: string; status: string }>(`/requests/${requestId}/collect`, { method: 'POST', headers: { 'X-Token': token }, body: JSON.stringify({ pin }) });

export const listMyVouchers = (token: string) =>
  call<{ vouchers: any[] }>('/requests/vouchers/mine', { headers: { 'X-Token': token } });

export const listCampaigns = () =>
  call<{ campaigns: any[] }>('/campaigns');

export const requestDonorOtp = (phone: string) =>
  signIn<{ ok: boolean; expires_in_seconds: number }>('/donor-auth/otp/request', { phone });

export const verifyDonorOtp = (phone: string, code: string) =>
  signIn<{ session_token: string; expires_at: string }>('/donor-auth/otp/verify', { phone, code });

export const logoutDonor = (donorSession: string) =>
  call<{ ok: boolean }>('/donor-auth/logout', { method: 'POST', headers: { 'X-Donor-Session': donorSession } });

export const createDonation = (donorSession: string, amountPence: number, isAnonymous: boolean, optInLedger: boolean) =>
  call<{ id: string; amount_pence: number; is_anonymous: boolean; opt_in_ledger: boolean; created_at: string }>(
    '/donations',
    { method: 'POST', headers: { 'X-Donor-Session': donorSession, 'Idempotency-Key': genIdempotencyKey() }, body: JSON.stringify({ amount_pence: amountPence, is_anonymous: isAnonymous, opt_in_ledger: optInLedger }) },
  );

export const listMyDonations = (donorSession: string) =>
  call<{ donations: any[] }>('/donations/mine', { headers: { 'X-Donor-Session': donorSession } });

export const createPledge = (donorSession: string, type: 'goods' | 'service_credit', description: string, locality: string, maxValuePence?: number) =>
  call<{ id: string; type: string; description: string; locality: string; max_value_pence: number | null; status: string; created_at: string }>(
    '/pledges',
    { method: 'POST', headers: { 'X-Donor-Session': donorSession }, body: JSON.stringify({ type, description, locality, max_value_pence: maxValuePence }) },
  );

export const listMyPledges = (donorSession: string) =>
  call<{ pledges: any[] }>('/pledges/mine', { headers: { 'X-Donor-Session': donorSession } });

export const expressMatchInterest = (token: string, requestId: string, opportunityId: string, title: string) =>
  call<{ id: string; opportunity_id: string; title: string; status: string; created_at: string }>(
    `/requests/match/${requestId}/interest`,
    { method: 'POST', headers: { 'X-Token': token }, body: JSON.stringify({ opportunity_id: opportunityId, title }) },
  );

/** Requester and donor sign-in. Throws an error whose message can be shown as it is. */
async function signIn<T>(path: string, body: object): Promise<T> {
  const res = await fetch(`${BASE}${path}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  }).catch(() => {
    throw new Error('Backend is not reachable. Please try again in a moment.');
  });
  if (!res.ok) {
    if (res.status === 401) {
      throw new Error('That code is wrong or has expired.');
    }
    if (res.status === 429) {
      throw new Error(path.endsWith('/otp/verify')
        ? 'Too many wrong codes. Try again in 15 minutes.'
        : 'Too many codes requested. Try again later.');
    }
    if (res.status === 502) {
      throw new Error('The code could not be sent. Check the number and try again.');
    }
    if (res.status === 422) {
      throw new Error('Please enter a valid phone number (at least 10 digits).');
    }
    if (res.status >= 500) {
      throw new Error('Backend is not reachable. Please try again in a moment.');
    }
    throw new Error(`Verification failed (${res.status}). Please try again.`);
  }
  return res.json();
}

/** Text a sign-in code to a requester. */
export const requestRequesterOtp = (phone: string) =>
  signIn<{ ok: boolean }>('/tokens/otp/request', { phone });

/** With a code from the SMS. Without one only in demo mode: production refuses it. */
export const signInRequester = (phone: string, code?: string) =>
  code
    ? signIn<{ token: string }>('/tokens/otp/verify', { phone, code })
    : signIn<{ token: string }>('/tokens', { phone });
export const setHouseholdSize = (token: string, size: number) =>
  call<{ household_size: number; declared_at: string }>(
    '/requests/household',
    { method: 'POST', headers: { 'X-Token': token }, body: JSON.stringify({ household_size: size }) },
  );

export const getHouseholdSize = (token: string) =>
  call<{ household_size: number | null; declared: boolean }>(
    '/requests/household', { headers: { 'X-Token': token } },
  );
export const getDonorLeaderboard = (limit = 20) =>
  call<{ leaderboard: { display_name: string; total_pence: number; gift_count: number }[] }>(
    `/donations/leaderboard?limit=${limit}`,
  );

export const getDonorProfile = (donorSession: string) =>
  call<{ display_name: string; opt_in_ledger: boolean; has_profile: boolean }>(
    '/donations/profile', { headers: { 'X-Donor-Session': donorSession } },
  );

export const updateDonorProfile = (donorSession: string, displayName: string, optInLedger: boolean) =>
  call<{ display_name: string; opt_in_ledger: boolean }>(
    '/donations/profile',
    { method: 'POST', headers: { 'X-Donor-Session': donorSession }, body: JSON.stringify({ display_name: displayName, opt_in_ledger: optInLedger }) },
  );
export const getOpportunities = () =>
  call<{ opportunities: { id: string; type: string; title: string; description: string; locality: string; commit: string; posted_at: string }[] }>(
    '/opportunities',
  );

export const getHelplines = () =>
  call<{ helplines: { id: string; name: string; number: string; sub: string; category: string }[] }>(
    '/helplines',
  );

export const getImpactStats = () =>
  call<{ bundles_delivered: number; utility_meters_paid: number; student_terms_paid: number }>(
    '/stats/impact',
  );

// Total donated in (paid gifts). Signed-in donors only; never shown on public pages.
export const getDonatedTotal = (donorSession: string) =>
  call<{ total_donated_pence: number; gift_count: number; donor_count: number }>(
    '/stats/donated', { headers: { 'X-Donor-Session': donorSession } },
  );

export const getDistribution = () =>
  call<{ total_pence: number; by_category: { category: string; label: string; count: number; total_pence: number; percentage: number }[] }>(
    '/stats/distribution',
  );
export const getNotifications = (token: string) =>
  call<{ notifications: { id: string; request_id: string | null; template: string; content: string; status: string; created_at: string; sent_at: string | null; read_at: string | null }[] }>(
    '/notifications/mine', { headers: { 'X-Token': token } },
  );

export const getUnreadNotificationCount = (token: string) =>
  call<{ unread_count: number }>('/notifications/unread_count', { headers: { 'X-Token': token } });

export const markNotificationRead = (token: string, notificationId: string) =>
  call<{ ok: boolean }>(`/notifications/${notificationId}/read`, {
    method: 'PATCH',
    headers: { 'X-Token': token },
  });

export const markAllNotificationsRead = (token: string) =>
  call<{ ok: boolean; marked: number }>('/notifications/read-all', {
    method: 'PATCH',
    headers: { 'X-Token': token },
  });

export const getPublicLedger = (limit = 20) =>
  call<{
    entry_count: number;
    chain_ok: boolean;
    broken_at: { index: number; reason: string } | null;
    last_entries: { id: string; object_hash: string; category: string; amount_pence: number; entry_hash_prefix: string; previous_hash_prefix: string; created_at: string }[];
  }>(`/ledger/public?limit=${limit}`);

export async function downloadPublicLedgerCsv(): Promise<void> {
  const res = await fetch(`${BASE}/ledger/public.csv`);
  if (!res.ok) throw new Error(`Download failed: ${res.status}`);
  const blob = await res.blob();
  const link = document.createElement('a');
  const url = URL.createObjectURL(blob);
  link.href = url;
  link.download = 'mutual-circle-ledger.csv';
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  URL.revokeObjectURL(url);
}

export const getPublicPartners = () =>
  call<{ partners: { id: string; name: string; type: string; region: string }[] }>(
    '/partners/public',
  );


// ═══════════════════════════════════════════════════════════════════════════
// Paystack (donations + pledges)
// ═══════════════════════════════════════════════════════════════════════════
// These throw instead of returning null, so callers can show the backend's
// reason (e.g. 409 "payment already in progress") to the donor.

export class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

async function callStrict<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${BASE}${path}`, {
      ...init,
      headers: { 'Content-Type': 'application/json', ...(init?.headers ??  {}) },
    });
  } catch {
    throw new ApiError('Could not reach the server. Please check your connection and try again.', 0);
  }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    if (res.status === 401) handleUnauthorized(path);
    throw new ApiError((data && data.reason) || `Request failed (HTTP ${res.status})`, res.status);
  }
  return data as T;
}

export type PaymentKind = 'donation' | 'pledge';

export interface PaystackCheckout {
  ok: boolean;
  reference: string;
  authorization_url: string;
}

export interface PaymentVerification {
  reference: string;
  status: 'pending' | 'paid' | 'failed' | 'abandoned';
  kind: PaymentKind;
  target_id: string;
  amount_pence: number;
  currency: string;
}

/** Opens a Paystack checkout. Redirect the browser to `authorization_url`. */
export const startPaystackCheckout = (kind: PaymentKind, donorSession: string, id: string) =>
  callStrict<PaystackCheckout>(
    `/${kind === 'donation' ? 'donations' : 'pledges'}/${encodeURIComponent(id)}/pay`,
    { method: 'POST', headers: { 'X-Donor-Session': donorSession, 'Idempotency-Key': genIdempotencyKey() }, body: '{}' },
  );

/** Asks the backend to confirm a payment with Paystack. */
export const verifyPaystackPayment = (donorSession: string, reference: string) =>
  callStrict<PaymentVerification>(
    `/payments/verify/${encodeURIComponent(reference)}`,
    { headers: { 'X-Donor-Session': donorSession } },
  );


export const sendSimulatorSms = async (from: string, text: string) => {
  const res = await fetch(`${BASE}/sms`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
    body: new URLSearchParams({ from, text }).toString()
  });
  if (!res.ok) throw new Error('SMS failed');
  return await res.json() as { reply: string };
};

export const sendSimulatorUssd = async (sessionId: string, serviceCode: string, phoneNumber: string, text: string) => {
  const res = await fetch(`${BASE}/ussd`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
    body: new URLSearchParams({ sessionId, serviceCode, phoneNumber, text }).toString()
  });
  if (!res.ok) throw new Error('USSD failed');
  return await res.text();
};


// ═══════════════════════════════════════════════════════════════════════════
// Tier 2 photo evidence (R.U.T.H 4.3 fallback path)
// ═══════════════════════════════════════════════════════════════════════════

export const uploadPoolEvidence = async (
  token: string,
  requestId: string,
  file: File,
): Promise<{ ok: boolean; request_id: string; status: string; filename: string } | null> => {
  try {
    const formData = new FormData();
    formData.append("file", file);
    const res = await fetch(`${BASE}/requests/pool/${requestId}/evidence`, {
      method: "POST",
      headers: { "X-Token": token },  // browser sets multipart boundary
      body: formData,
    });
    if (!res.ok) {
      const body = await res.text().catch(() => "");
      console.error(`[api] upload-evidence HTTP ${res.status}: ${body.slice(0, 200)}`);
      return null;
    }
    return await res.json();
  } catch (e) {
    console.error("[upload-evidence]", e);
    return null;
  }
};

// ── Intake Surveys ────────────────────────────────────────────────────────

export const getBasketPreview = (familySize: number) =>
  call<{ items: { category: string; amount_pence: number }[] }>(`/surveys/basket-preview?family_size=${familySize}`);

export const getSurveyStatus = (token: string, requestId: string | null) =>
  call<{ has_intake: boolean; can_submit_intake: boolean; can_submit_followup: boolean; request_status: string; family_size: number | null }>(`/surveys/status${requestId ? `?request_id=${requestId}` : ''}`, {
    headers: { 'X-Token': token },
  });

export const submitIntake = (token: string, data: { request_id: string | null; family_size: number; work_status: string; industry: string; primary_need: string; urgency: string; duration_in_need: string; willing_to_give_back: boolean; consent_to_aggregate: boolean; consent_to_followup: boolean; submitted_via?: string }) =>
  call<{ ok: boolean; survey_id: string; basket_recommendation: any }>('/surveys/intake', {
    method: 'POST',
    headers: { 'X-Token': token, 'Content-Type': 'application/json' },
    body: JSON.stringify(data),
  });
