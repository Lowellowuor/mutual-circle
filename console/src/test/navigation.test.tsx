import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import { App } from '../App';
import { canOpen, NAV, type Role } from '../lib/roles';
import { fakeServer, refused, signedIn } from './server';

const EXPECTED: [Role[], string[]][] = [
  [['admin'], ['Home', 'Payouts', 'Staff']],
  [['enrolment'], ['Home', 'Lockers']],
  [['fulfilment'], ['Home', 'Requests', 'Payouts', 'Lockers']],
  [['audit'], ['Home', 'Requests', 'Lockers', 'Audit', 'Ledger']],
  [['finance'], ['Home', 'Payouts', 'Ledger']],
  [['admin', 'fulfilment'], ['Home', 'Requests', 'Payouts', 'Lockers', 'Staff']],
];

describe('navigation', () => {
  it.each(EXPECTED)('%j sees only %j', async (roles, labels) => {
    fakeServer({ 'GET /console/auth/session': signedIn(...roles), 'GET /console/home': { body: {} } });
    render(<App />);
    const list = within(await screen.findByRole('navigation', { name: 'Main' })).getByRole('list');
    expect(within(list).getAllByRole('link').map((a) => a.textContent)).toEqual(labels);
  });

  it('refuses a typed address outside the role, without asking the server for it', async () => {
    window.history.replaceState(null, '', '/staff');
    const { calls } = fakeServer({ 'GET /console/auth/session': signedIn('fulfilment') });
    render(<App />);
    expect(await screen.findByText(/your role does not include it/)).toBeVisible();
    expect(calls.map((c) => c.path)).toEqual(['/console/auth/session']);
  });

  it('matches whole path segments only', () => {
    expect(canOpen('/requests/123', ['audit'])).toBe(true);
    expect(canOpen('/requestsx', ['audit'])).toBe(false);
    expect(canOpen('/requests/123', ['admin'])).toBe(false);
    expect(canOpen('/account', ['enrolment'])).toBe(true);
    expect(NAV.filter((n) => canOpen(n.path, [])).map((n) => n.path)).toEqual(['/']);
  });
});

describe('payout approvals', () => {
  const payout = {
    request_id: 'abcdef12-0000-4000-8000-000000000000',
    requested_by_name: 'Otieno',
    requested_at: '2026-01-01T00:00:00Z',
    method: 'settlement',
    note: null,
    id: 'version-1',
    recipient: { type: 'utility', name: 'KPLC Prepaid', institution_id: 'inst-1', paybill_number: '888880', account_number: '12345678' },
    category: 'school_fee',
    amount_pence: 1_200_000,
  };
  const base = { 'GET /console/auth/session': signedIn('finance') };

  it('offers approval only when the server says this person may approve', async () => {
    window.history.replaceState(null, '', '/payouts');
    fakeServer({
      ...base,
      'GET /admin/payouts/pending': { body: { pending: [{ ...payout, needs_senior_approver: true, can_approve: false, is_mine: true }], unsent_transfers: [] } },
    });
    render(<App />);
    expect(await screen.findByText('KES 12,000')).toBeVisible();
    expect(screen.getByText(/someone else must approve it/)).toBeVisible();
    expect(screen.queryByRole('button', { name: 'Approve' })).not.toBeInTheDocument();
  });

  it('keeps the dialog open and explains when an approval is refused', async () => {
    window.history.replaceState(null, '', '/payouts');
    fakeServer({
      ...base,
      'GET /admin/payouts/pending': { body: { pending: [{ ...payout, needs_senior_approver: true, can_approve: true, is_mine: false }], unsent_transfers: [] } },
      [`POST /admin/payouts/${payout.request_id}/approve`]: refused(409, 'Already decided'),
    });
    const user = userEvent.setup();
    render(<App />);
    await user.click(await screen.findByRole('button', { name: 'Approve' }));
    const dialog = screen.getByRole('dialog', { name: 'Approve KES 12,000?' });
    await user.click(within(dialog).getByRole('button', { name: 'Approve' }));
    expect(await within(dialog).findByRole('alert')).toHaveTextContent('Already decided');
  });
});

describe('staff', () => {
  it('creates an invite and shows its link once', async () => {
    window.history.replaceState(null, '', '/staff');
    const { calls } = fakeServer({
      'GET /console/auth/session': signedIn('admin'),
      'GET /console/staff': { body: { staff: [] } },
      'POST /console/staff/invites': { body: { id: 'p-1', link: 'http://localhost:5180/accept-invite#secret', expires_at: '2030-01-01T00:00:00Z' } },
    });
    const user = userEvent.setup();
    render(<App />);
    await user.click(await screen.findByRole('button', { name: 'Invite' }));
    await user.type(screen.getByLabelText('Name'), 'Achieng');
    await user.type(screen.getByLabelText('Email or phone'), 'achieng@example.org');
    await user.selectOptions(screen.getByLabelText('Work'), 'audit');
    await user.click(screen.getByRole('button', { name: 'Create invite' }));
    expect(await screen.findByLabelText('Invite link')).toHaveValue('http://localhost:5180/accept-invite#secret');
    expect(calls.find((c) => c.method === 'POST')?.body).toEqual({ display_name: 'Achieng', email: 'achieng@example.org', roles: ['audit'] });
  });
});
