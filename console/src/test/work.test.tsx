import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { readFileSync } from 'node:fs';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { App } from '../App';
import type { Role } from '../lib/roles';
import { fakeServer, refused, signedIn } from './server';

const ID = 'abcdef12-0000-4000-8000-000000000000';
const open = (path: string, role: Role, routes: Parameters<typeof fakeServer>[0]) => {
  window.history.replaceState(null, '', path);
  const server = fakeServer({ 'GET /console/auth/session': signedIn(role), ...routes });
  render(<App />);
  return server;
};

describe('Paystack transfer', () => {
  const school = { id: 'inst-1', name: 'Olympic Primary', type: 'school', paybill_number: '522522', account_number: null, active: true, can_transfer: true };
  const recipient = { type: 'school', name: 'Olympic Primary', institution_id: 'inst-1', paybill_number: '522522', account_number: 'ADM-204' };
  const request = {
    id: ID, type: 'pool', category: 'school_fee', amount_pence: 900_000, tier: 3, status: 'verified',
    created_at: '2026-01-01T00:00:00Z', reference: 'ADM-204', has_evidence: true,
    approval_status: null, approval_method: null, approval_recipient: null, cancel_reason: null, approval_is_mine: false,
  };
  const pending = {
    id: 'version-1', request_id: ID, requested_by_name: 'Otieno', requested_at: '2026-01-01T00:00:00Z', method: 'transfer', note: null,
    recipient, category: 'school_fee', amount_pence: 900_000,
    needs_senior_approver: true, can_approve: true, is_mine: false,
  };
  const unsent = { request_id: ID, recipient, category: 'school_fee', amount_pence: 900_000 };

  it('is asked for by fulfilment, to a named institution', async () => {
    const { calls } = open('/payouts', 'fulfilment', {
      'GET /console/requests': { body: { requests: [request], has_more: false } },
      'GET /admin/payouts/pending': { body: { pending: [], unsent_transfers: [] } },
      'GET /admin/institutions': { body: { institutions: [school, { ...school, id: 'inst-2', name: 'No Paybill', can_transfer: false }] } },
      [`POST /admin/payouts/${ID}/request`]: { body: {} },
    });
    const user = userEvent.setup();
    await user.click(await screen.findByRole('tab', { name: /Institutions/ }));
    await user.click(await screen.findByRole('button', { name: 'Ask for approval' }));
    const dialog = within(screen.getByRole('dialog'));
    expect(dialog.getByRole('button', { name: 'Ask for approval' })).toBeDisabled();
    expect(await dialog.findByRole('option', { name: 'Olympic Primary, paybill 522522' })).toBeInTheDocument();
    expect(dialog.queryByRole('option', { name: /No Paybill/ })).not.toBeInTheDocument();
    await user.selectOptions(dialog.getByLabelText('Pay to'), 'inst-1');
    expect(screen.getByRole('dialog')).toHaveTextContent('Account ADM-204');
    await user.click(dialog.getByRole('button', { name: 'Ask for approval' }));
    expect(await screen.findByText('Sent for approval')).toBeInTheDocument();
    expect(calls.find((c) => c.method === 'POST')?.body).toEqual({ method: 'transfer', note: '', institution_id: 'inst-1' });
  });

  it('is approved by finance, and can be sent again if it fails', async () => {
    const queue = { pending: [pending], unsent_transfers: [] as object[] };
    const { calls } = open('/payouts', 'finance', {
      'GET /admin/payouts/pending': () => ({ body: queue }),
      [`POST /admin/payouts/${ID}/approve`]: () => {
        queue.pending = [];
        queue.unsent_transfers = [unsent];
        return refused(400, 'Approved but disbursement failed: no reply');
      },
      [`POST /admin/institutional-payments/${ID}/disburse`]: () => {
        queue.unsent_transfers = [];
        return { body: { already_sent: true, status: 'paid' } };
      },
    });
    const user = userEvent.setup();
    const button = await screen.findByRole('button', { name: 'Approve' });
    for (const detail of ['Olympic Primary', '522522', 'ADM-204']) expect(screen.getByText(detail)).toBeVisible();
    await user.click(button);
    expect(screen.getByRole('dialog')).toHaveTextContent('Pay toOlympic PrimaryPaybill522522AccountADM-204');
    expect(screen.getByRole('dialog')).toHaveTextContent('Paystack sends the money');
    await user.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Approve' }));
    expect(await screen.findByText(/Approved but disbursement failed/)).toBeVisible();
    // It approves the version on screen, not whatever is newest.
    expect(calls.find((c) => c.method === 'POST')?.body).toEqual({ approval_id: 'version-1' });
    await user.click(screen.getByRole('button', { name: 'Cancel' }));

    await user.click(await screen.findByRole('button', { name: 'Send again' }));
    await user.click(screen.getByRole('button', { name: 'Send transfer' }));
    expect(await screen.findByText(/had gone through, so nothing was sent again/)).toBeInTheDocument();
    expect(calls.at(-2)?.path).toBe(`/admin/institutional-payments/${ID}/disburse`);
  });

  it('can be changed after approval, which starts the approval again', async () => {
    const { calls } = open('/payouts', 'fulfilment', {
      'GET /console/requests': {
        body: {
          requests: [{ ...request, category: 'hospital_invoice', approval_status: 'approved', approval_method: 'voucher', approval_is_mine: true,
            approval_recipient: { type: 'hospital', name: 'Mbagathi Hospital', institution_id: null, paybill_number: null, account_number: null } }],
          has_more: false,
        },
      },
      'GET /admin/payouts/pending': { body: { pending: [], unsent_transfers: [] } },
      'GET /admin/institutions': { body: { institutions: [] } },
      [`POST /admin/payouts/${ID}/request`]: { body: {} },
    });
    const user = userEvent.setup();
    await user.click(await screen.findByRole('tab', { name: /Institutions/ }));
    await user.click(await screen.findByRole('button', { name: 'Change' }));
    const dialog = within(screen.getByRole('dialog'));
    expect(screen.getByRole('dialog')).toHaveTextContent('Any change cancels the earlier approval');
    expect(dialog.getByLabelText('Name')).toHaveValue('Mbagathi Hospital');
    await user.clear(dialog.getByLabelText('Name'));
    expect(dialog.getByRole('button', { name: 'Ask for approval' })).toBeDisabled();
    await user.selectOptions(dialog.getByLabelText('Voucher for'), 'retailer');
    await user.type(dialog.getByLabelText('Name'), 'Goodlife Pharmacy');
    await user.click(dialog.getByRole('button', { name: 'Ask for approval' }));
    expect(await screen.findByText('Sent for approval')).toBeInTheDocument();
    expect(calls.find((c) => c.method === 'POST')?.body).toEqual({
      method: 'voucher', note: '', partner_name: 'Goodlife Pharmacy', partner_type: 'retailer',
    });
  });

  it('issues a voucher once approved, and shows its PIN once', async () => {
    const { calls } = open('/payouts', 'fulfilment', {
      'GET /console/requests': {
        body: {
          requests: [{ ...request, category: 'hospital_invoice', approval_status: 'approved', approval_method: 'voucher', approval_is_mine: true,
            approval_recipient: { type: 'hospital', name: 'Mbagathi Hospital', institution_id: null, paybill_number: null, account_number: null } }],
          has_more: false,
        },
      },
      'GET /admin/payouts/pending': { body: { pending: [], unsent_transfers: [] } },
      [`POST /fulfilment/requests/${ID}/voucher`]: { body: { pin: '482913', partner_name: 'Mbagathi Hospital', expires_at: '2030-01-01T00:00:00Z' } },
    });
    const user = userEvent.setup();
    await user.click(await screen.findByRole('tab', { name: /Institutions/ }));
    await user.click(await screen.findByRole('button', { name: 'Issue voucher' }));
    expect(screen.getByRole('dialog')).toHaveTextContent('Mbagathi Hospital');
    await user.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Issue voucher' }));
    expect(await screen.findByText('482913')).toBeVisible();
    // The server uses the hospital that was approved, so the console sends none.
    expect(calls.find((c) => c.method === 'POST')?.body).toBeUndefined();
    await user.click(screen.getByRole('button', { name: 'Done' }));
    expect(screen.queryByText('482913')).not.toBeInTheDocument();
  });
});

describe('my account', () => {
  const me = {
    display_name: 'Wanjiru Kamau', email: 'w@example.org', phone: null, roles: ['audit'],
    password_changed_at: '2026-01-01T00:00:00Z', recovery_codes_left: 1,
    sessions: [{ id: 's-1', current: true, created_at: '2026-01-01T00:00:00Z', last_seen_at: '2026-01-01T00:00:00Z', ip_address: null, user_agent: null }],
  };

  it('changes the password, and explains a wrong one without signing out', async () => {
    let tries = 0;
    const { calls } = open('/account', 'audit', {
      'GET /console/me': { body: me },
      'POST /console/me/password': () => (tries++ ? { body: { ok: true } } : refused(403, 'Your current password is not right')),
    });
    const user = userEvent.setup();
    const current = await screen.findByLabelText('Current password');
    await user.type(current, 'Wrong-Password-1');
    await user.type(screen.getByLabelText('New password'), 'Mango-Sunrise-42');
    await user.click(screen.getByRole('button', { name: 'Change password' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Your current password is not right');

    await user.clear(current);
    await user.type(current, 'Old-Password-123');
    await user.click(screen.getByRole('button', { name: 'Change password' }));
    await waitFor(() => expect(current).toHaveValue(''));
    // The toast, next to the label that was already there.
    expect(await screen.findAllByText('Password changed')).toHaveLength(2);
    expect(calls.findLast((c) => c.method === 'POST')?.body).toEqual({ current_password: 'Old-Password-123', new_password: 'Mango-Sunrise-42' });
  });

  it('makes new recovery codes with password and authenticator', async () => {
    const { calls } = open('/account', 'audit', {
      'GET /console/me': { body: me },
      'POST /console/me/recovery-codes': { body: { recovery_codes: ['AAAA-BBBB-CCCC-DDDD'] } },
    });
    const user = userEvent.setup();
    expect(await screen.findByText('1 left')).toBeVisible();
    await user.click(screen.getByRole('button', { name: 'Make new codes' }));
    const dialog = within(screen.getByRole('dialog'));
    await user.type(dialog.getByLabelText('Password'), 'Old-Password-123');
    expect(dialog.getByRole('button', { name: 'Make new codes' })).toBeDisabled();
    await user.type(dialog.getByLabelText('Authenticator code'), '123456');
    await user.click(dialog.getByRole('button', { name: 'Make new codes' }));

    expect(await screen.findByText('AAAA-BBBB-CCCC-DDDD')).toBeVisible();
    expect(calls.find((c) => c.method === 'POST')?.body).toEqual({ password: 'Old-Password-123', totp_code: '123456' });
    // They cannot be dismissed by accident.
    await user.keyboard('{Escape}');
    expect(screen.queryByRole('button', { name: 'Close' })).not.toBeInTheDocument();
    expect(screen.getByText('AAAA-BBBB-CCCC-DDDD')).toBeVisible();
    await user.click(screen.getByLabelText('I have saved these codes'));
    await user.click(screen.getByRole('button', { name: 'Done' }));
    expect(screen.queryByText('AAAA-BBBB-CCCC-DDDD')).not.toBeInTheDocument();
  });
});

it('resetting an authenticator gives the admin a link to pass on', async () => {
  const person = {
    id: 'p-2', display_name: 'Amina Yusuf', email: 'amina@example.org', phone: null, roles: ['audit'],
    status: 'active', totp_enabled: true, last_login_at: null, link: null,
  };
  const { calls } = open('/staff', 'admin', {
    'GET /console/staff': () => ({ body: { staff: [{ ...person, totp_enabled: !calls.some((c) => c.method === 'POST') }] } }),
    'POST /console/staff/p-2/reset-authenticator': {
      body: { id: 'p-2', link: 'http://localhost:5180/accept-invite#reset-token', expires_at: '2030-01-01T00:00:00Z' },
    },
  });
  const user = userEvent.setup();
  await user.click(await screen.findByRole('button', { name: 'Actions for Amina Yusuf' }));
  await user.click(screen.getByRole('button', { name: 'Reset authenticator' }));
  await user.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Reset authenticator' }));
  expect(await screen.findByLabelText('Invite link')).toHaveValue('http://localhost:5180/accept-invite#reset-token');
  expect(await screen.findByText('Needs authenticator')).toBeInTheDocument();
});

describe('PDF evidence', () => {
  const pdf = new Uint8Array(readFileSync('src/test/bill.pdf'));
  const detail = {
    id: ID, type: 'pool', category: 'school_fee', amount_pence: 900_000, tier: 3, status: 'pending_check',
    created_at: '2026-01-01T00:00:00Z', updated_at: '2026-01-01T00:00:00Z', reference: 'ADM-204', has_evidence: true,
    evidence_submitted_at: '2026-01-01T00:00:00Z', can_review: true, needs_second_approver: true, approval: null, payment: null, history: [],
  };
  const routes = {
    [`GET /console/requests/${ID}`]: { body: detail },
    [`GET /audit/evidence/${ID}/photo`]: { file: { bytes: pdf, type: 'application/pdf' } },
  };
  let shown: Blob[];
  const viewer = (available: boolean) => vi.stubGlobal('navigator', Object.create(navigator, { pdfViewerEnabled: { value: available } }));

  beforeEach(() => {
    shown = [];
    URL.createObjectURL = (blob: Blob) => `blob:evidence-${shown.push(blob)}`;
    URL.revokeObjectURL = () => {};
    return () => vi.unstubAllGlobals();
  });

  it('is handed to the browser viewer whole and typed as a PDF', async () => {
    viewer(true);
    open(`/requests/${ID}`, 'audit', routes);
    const frame = await screen.findByTitle('Bill sent by the requester');
    expect(frame).toHaveAttribute('src', 'blob:evidence-1');
    // A sandboxed frame shows nothing: browsers refuse to load their PDF viewer in one.
    expect(frame).not.toHaveAttribute('sandbox');
    expect(shown[0]?.type).toBe('application/pdf');
    expect(new Uint8Array(await shown[0]!.arrayBuffer())).toEqual(pdf);
  });

  it('offers the file when the browser has no PDF viewer', async () => {
    viewer(false);
    open(`/requests/${ID}`, 'audit', routes);
    const button = await screen.findByRole('button', { name: 'Open PDF' });
    expect(screen.queryByTitle('Bill sent by the requester')).not.toBeInTheDocument();
    const saved = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});
    await userEvent.click(button);
    await waitFor(() => expect(saved).toHaveBeenCalledOnce());
    expect((saved.mock.contexts[0] as HTMLAnchorElement).download).toBe('bill-ABCDEF12.pdf');
  });
});
