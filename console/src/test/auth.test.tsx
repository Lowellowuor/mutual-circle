import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import { App } from '../App';
import { fakeServer, refused, signedIn } from './server';

const NO_SESSION = { 'GET /console/auth/session': refused(401, 'Sign in again') };

async function typeDetails() {
  const user = userEvent.setup();
  await user.type(await screen.findByLabelText('Phone number or email'), ' wanjiru@example.org ');
  await user.type(screen.getByLabelText('Password'), 'Correct-horse-9-battery');
  await user.click(screen.getByRole('button', { name: 'Send SMS code' }));
  await user.type(await screen.findByLabelText('Authenticator code'), '123456');
  return user;
}

describe('sign in', () => {
  it('sends the password and code together, then opens the console', async () => {
    const { calls } = fakeServer({ ...NO_SESSION, 'POST /console/auth/sms-code': { body: { ok: true } },
      'POST /console/auth/login': signedIn('audit'), 'GET /console/home': { body: {} } });
    render(<App />);
    const user = await typeDetails();
    expect(calls.some((c) => c.path === '/console/auth/login')).toBe(false);
    await user.click(screen.getByRole('button', { name: 'Sign in' }));

    expect(await screen.findByRole('heading', { name: 'Hello, Wanjiru' })).toBeVisible();
    const login = calls.find((c) => c.path === '/console/auth/login');
    expect(login?.body).toEqual({ identifier: 'wanjiru@example.org', password: 'Correct-horse-9-battery', sms_code: '123456' });
    expect(login?.credentials).toBe('include');
  });

  it('does not say which detail was wrong, and asks for a new code', async () => {
    fakeServer({ ...NO_SESSION, 'POST /console/auth/sms-code': { body: { ok: true } },
      'POST /console/auth/login': refused(401, 'Invalid credentials') });
    render(<App />);
    const user = await typeDetails();
    await user.click(screen.getByRole('button', { name: 'Sign in' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(/phone, password or SMS code/i);
    expect(screen.getByLabelText('Authenticator code')).toHaveValue('');
  });

  it('signs in with a recovery code and says how many are left', async () => {
    const reply = signedIn('audit').body as object;
    const { calls } = fakeServer({
      ...NO_SESSION,
      'POST /console/auth/sms-code': { body: { ok: true } },
      'POST /console/auth/login': { body: { ...reply, recovery_codes_left: 3 } },
      'GET /console/home': { body: {} },
    });
    render(<App />);
    const user = await typeDetails();
    await user.click(screen.getByRole('button', { name: 'Use a recovery code instead' }));
    const submit = screen.getByRole('button', { name: 'Sign in' });
    expect(submit).toBeDisabled();
    await user.type(screen.getByLabelText('Recovery code'), 'AAAA-BBBB-CCCC-DDDD');
    await user.click(submit);

    expect(await screen.findByText('3 left.')).toBeVisible();
    expect(calls.find((c) => c.path === '/console/auth/login')?.body).toEqual({
      identifier: 'wanjiru@example.org',
      password: 'Correct-horse-9-battery',
      recovery_code: 'AAAA-BBBB-CCCC-DDDD',
    });
    await user.click(screen.getByRole('button', { name: 'Got it' }));
    expect(screen.queryByText('3 left.')).not.toBeInTheDocument();
  });

  it('shows the locked state after too many attempts', async () => {
    fakeServer({ ...NO_SESSION, 'POST /console/auth/sms-code': { body: { ok: true } },
      'POST /console/auth/login': refused(429, 'Too many attempts') });
    render(<App />);
    const user = await typeDetails();
    await user.click(screen.getByRole('button', { name: 'Sign in' }));
    expect(await screen.findByRole('heading', { name: 'Too many attempts' })).toBeVisible();
    await user.click(screen.getByRole('button', { name: 'Back to sign in' }));
    expect(screen.getByLabelText('Password')).toHaveValue('');
  });

  it('tells a lost connection apart from being signed out', async () => {
    fakeServer({ 'GET /console/auth/session': { status: 503 } });
    render(<App />);
    expect(await screen.findByRole('heading', { name: 'Cannot reach the server' })).toBeVisible();
  });
});

describe('session', () => {
  it('shows the expired state when the server ends the session', async () => {
    fakeServer({ 'GET /console/auth/session': signedIn('audit'), 'GET /console/home': refused(401, 'Session ended') });
    render(<App />);
    expect(await screen.findByRole('heading', { name: 'Your session has ended' })).toBeVisible();
    await userEvent.click(screen.getByRole('button', { name: 'Sign in again' }));
    expect(await screen.findByLabelText('Phone number or email')).toBeVisible();
  });

  it('sends the CSRF token when changing something, and keeps nothing in browser storage', async () => {
    const { calls } = fakeServer({ 'GET /console/auth/session': signedIn('audit'), 'GET /console/home': { body: {} }, 'POST /console/auth/logout': {} });
    render(<App />);
    await userEvent.click(await screen.findByRole('button', { name: 'Sign out' }));
    expect(await screen.findByLabelText('Phone number or email')).toBeVisible();
    expect(calls.find((c) => c.path === '/console/auth/logout')?.headers['X-CSRF-Token']).toBe('csrf-1');
    expect(calls.find((c) => c.path === '/console/home')?.headers['X-CSRF-Token']).toBeUndefined();
    expect(JSON.stringify({ ...localStorage, ...sessionStorage })).not.toContain('csrf');
  });
});

describe('accept invite', () => {
  const invite = { purpose: 'invite', display_name: 'Otieno', roles: ['fulfilment'], expires_at: '2030-01-01T00:00:00Z' };
  const setup = { secret: 'ABCDEF234567', provisioning_uri: 'otpauth://totp/x?secret=ABCDEF234567' };

  it('sets a password, shows the QR code, and confirms with a code', async () => {
    window.history.replaceState(null, '', '/accept-invite#token-1');
    const { calls } = fakeServer({
      ...NO_SESSION,
      'POST /console/invites/lookup': { body: invite },
      'POST /console/invites/start': { body: setup },
      'POST /console/invites/confirm': { body: { ok: true, recovery_codes: ['AAAA-BBBB-CCCC-DDDD', 'EEEE-FFFF-GGGG-HHHH'] } },
    });
    const user = userEvent.setup();
    render(<App />);
    expect(await screen.findByRole('heading', { name: 'Welcome, Otieno' })).toBeVisible();

    const next = screen.getByRole('button', { name: 'Continue' });
    await user.type(screen.getByLabelText('New password'), 'weak');
    await user.type(screen.getByLabelText('Password again'), 'weak');
    expect(next).toBeDisabled();
    await user.clear(screen.getByLabelText('New password'));
    await user.type(screen.getByLabelText('New password'), 'Mango-Sunrise-42');
    expect(next).toBeDisabled();
    await user.clear(screen.getByLabelText('Password again'));
    await user.type(screen.getByLabelText('Password again'), 'Mango-Sunrise-42');
    await user.click(next);

    expect(await screen.findByTitle('Authenticator QR code')).toBeInTheDocument();
    expect(screen.getByText('ABCDEF234567')).toBeInTheDocument();
    await user.type(screen.getByLabelText('Code from the app'), '654321');
    await user.click(screen.getByRole('button', { name: 'Confirm' }));

    // The codes are shown once, and nobody can rush past them.
    const codes = within(await screen.findByRole('list', { name: 'Recovery codes' })).getAllByRole('listitem');
    expect(codes.map((c) => c.textContent)).toEqual(['AAAA-BBBB-CCCC-DDDD', 'EEEE-FFFF-GGGG-HHHH']);
    expect(screen.getByRole('button', { name: 'Done' })).toBeDisabled();
    await user.click(screen.getByLabelText('I have saved these codes'));
    await user.click(screen.getByRole('button', { name: 'Done' }));
    expect(await screen.findByRole('heading', { name: 'You are all set' })).toBeVisible();

    expect(calls.find((c) => c.path.endsWith('/confirm'))?.body).toEqual({ token: 'token-1', totp_code: '654321' });
    expect(calls.every((c) => !c.path.includes('token-1'))).toBe(true);
  });

  it('explains a used or expired link', async () => {
    window.history.replaceState(null, '', '/accept-invite#old');
    fakeServer({ ...NO_SESSION, 'POST /console/invites/lookup': refused(410, 'This link has expired or was already used') });
    render(<App />);
    expect(await screen.findByText('This link has expired or was already used')).toBeVisible();
    expect(screen.queryByLabelText('New password')).not.toBeInTheDocument();
  });

  it('asks for the current password when only the authenticator is being replaced', async () => {
    window.history.replaceState(null, '', '/accept-invite#reset');
    fakeServer({ ...NO_SESSION, 'POST /console/invites/lookup': { body: { ...invite, purpose: 'totp_reset' } } });
    render(<App />);
    expect(await screen.findByRole('heading', { name: 'New authenticator' })).toBeVisible();
    await waitFor(() => expect(screen.queryByLabelText('Password again')).not.toBeInTheDocument());
  });
});
