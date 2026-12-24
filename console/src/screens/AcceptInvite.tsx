import { Check, Circle } from 'lucide-react';
import { QRCodeSVG } from 'qrcode.react';
import { useEffect, useState, type FormEvent } from 'react';
import { api, messageOf } from '../lib/api';
import { passwordLooksStrong, passwordRules } from '../lib/password';
import { ROLE_LABEL, type Role } from '../lib/roles';
import { navigate } from '../lib/router';
import { useSession } from '../lib/session';
import { Button, CodeField, Field, Problem, Skeleton } from '../ui/kit';
import { RecoveryCodes } from '../ui/RecoveryCodes';
import { AuthCard } from './SignIn';

interface Invite {
  purpose: 'invite' | 'totp_reset';
  display_name: string;
  roles: Role[];
  sms_available?: boolean;
}
interface Setup {
  secret: string;
  provisioning_uri: string;
}

const post = <T,>(path: string, body: object) => api<T>(path, { method: 'POST', body, anonymous: true });

export function AcceptInvite() {
  // The token sits after '#', so browsers never send it to the web host.
  const [token] = useState(() => window.location.hash.slice(1));
  const { refresh } = useSession();
  const [invite, setInvite] = useState<Invite | null>(null);
  const [dead, setDead] = useState<string | null>(token ? null : 'This link is incomplete.');
  const [setup, setSetup] = useState<Setup | null>(null);
  const [codes, setCodes] = useState<string[] | null>(null);
  const [done, setDone] = useState(false);
  const [password, setPassword] = useState('');
  const [again, setAgain] = useState('');
  const [code, setCode] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [mode, setMode] = useState<'app' | 'sms'>('app');

  useEffect(() => {
    if (!token) return;
    post<Invite>('/console/invites/lookup', { token }).then(setInvite, (problem) => setDead(messageOf(problem)));
  }, [token]);

  const run = (work: () => Promise<void>) => async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await work();
    } catch (problem) {
      setCode('');
      setError(messageOf(problem));
    } finally {
      setBusy(false);
    }
  };

  const toSignIn = () => {
    navigate('/', { replace: true });
    void refresh();
  };

  if (dead) {
    return (
      <AuthCard title="This link does not work" note={dead}>
        <p className="mb-6 text-muted">Ask an admin to send you a new one.</p>
        <Button tone="quiet" className="w-full" onClick={toSignIn}>
          Go to sign in
        </Button>
      </AuthCard>
    );
  }
  if (!invite) {
    return (
      <AuthCard title="Opening your link">
        <Skeleton rows={2} />
      </AuthCard>
    );
  }
  if (done) {
    return (
      <AuthCard title="You are all set" note={mode === 'sms' ? 'Sign in with your phone number and password. We will text you a code.' : 'Sign in with your password and the next code from your app.'}>
        <Button className="w-full" onClick={toSignIn}>
          Go to sign in
        </Button>
      </AuthCard>
    );
  }

  if (codes) {
    return (
      <AuthCard title="Save your recovery codes" note="If you lose your phone, each one signs you in once. Keep them away from it. They are shown only now.">
        <RecoveryCodes codes={codes} onDone={() => setDone(true)} />
      </AuthCard>
    );
  }

  const isInvite = invite.purpose === 'invite';
  if (setup) {
    const confirm = run(async () => {
      const reply =
        mode === 'sms'
          ? await post<{ recovery_codes: string[] }>('/console/invites/confirm-sms', { token, sms_code: code })
          : await post<{ recovery_codes: string[] }>('/console/invites/confirm', { token, totp_code: code });
      if (reply.recovery_codes.length === 0) setDone(true);
      else setCodes(reply.recovery_codes);
    });
    const textMe = async () => {
      setBusy(true);
      setError(null);
      try {
        await post('/console/invites/sms-code', { token });
        setMode('sms');
        setCode('');
      } catch (problem) {
        setError(messageOf(problem));
      } finally {
        setBusy(false);
      }
    };
    return (
      <AuthCard title={mode === 'sms' ? 'Enter the SMS code' : 'Set up your authenticator'} note={mode === 'sms' ? 'We texted a 6-digit code to your phone.' : 'Scan this with an authenticator app. It is shown only once.'}>
        <form onSubmit={confirm} className="space-y-4">
          <div className={mode === 'sms' ? 'hidden' : 'mx-auto w-fit rounded-3xl bg-white p-4'}>
            <QRCodeSVG value={setup.provisioning_uri} size={176} fgColor="#0B1F0F" title="Authenticator QR code" />
          </div>
          <details className={mode === 'sms' ? 'hidden' : 'text-center text-[13px] text-muted'}>
            <summary className="cursor-pointer">Cannot scan it?</summary>
            <p className="mt-2">Enter this key in the app:</p>
            <code className="mt-1 block font-mono break-all text-text select-all">{setup.secret}</code>
          </details>
          <CodeField label={mode === 'sms' ? 'SMS code' : 'Code from the app'} value={code} onChange={setCode} />
          {error && <Problem>{error}</Problem>}
          <Button type="submit" busy={busy} disabled={code.length !== 6} className="w-full">
            Confirm
          </Button>
          {invite.sms_available && (
            <Button tone="quiet" className="w-full" disabled={busy} onClick={() => void textMe()}>
              {mode === 'sms' ? 'Resend SMS code' : 'Text me a code instead'}
            </Button>
          )}
          {mode === 'sms' && (
            <button
              type="button"
              onClick={() => {
                setMode('app');
                setCode('');
                setError(null);
              }}
              className="w-full rounded-full py-1 text-[13px] text-muted underline underline-offset-4 hover:text-text"
            >
              Use an authenticator app instead
            </button>
          )}
        </form>
      </AuthCard>
    );
  }

  const start = run(async () => setSetup(await post<Setup>('/console/invites/start', { token, password })));
  const ready = isInvite ? passwordLooksStrong(password) && password === again : password.length > 0;
  return (
    <AuthCard
      title={isInvite ? `Welcome, ${invite.display_name}` : 'New authenticator'}
      note={
        isInvite
          ? `You are joining as ${invite.roles.map((r) => ROLE_LABEL[r]).join(' and ')}. Choose a password.`
          : 'Enter your current password to continue.'
      }
    >
      <form onSubmit={start} className="space-y-4">
        <Field
          label={isInvite ? 'New password' : 'Password'}
          type="password"
          autoComplete={isInvite ? 'new-password' : 'current-password'}
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          autoFocus
          required
        />
        {isInvite && (
          <>
            <PasswordRules password={password} />
            <Field
              label="Password again"
              type="password"
              autoComplete="new-password"
              value={again}
              onChange={(e) => setAgain(e.target.value)}
              hint={again && again !== password ? 'These do not match yet' : undefined}
              required
            />
          </>
        )}
        {error && <Problem>{error}</Problem>}
        <Button type="submit" busy={busy} disabled={!ready} className="w-full">
          Continue
        </Button>
      </form>
    </AuthCard>
  );
}

export function PasswordRules({ password }: { password: string }) {
  return (
    <ul className="space-y-1 text-[13px]">
      {passwordRules(password).map((rule) => (
        <li key={rule.label} className={rule.ok ? 'flex items-center gap-2' : 'flex items-center gap-2 text-muted'}>
          {rule.ok ? <Check size={14} aria-label="Done:" /> : <Circle size={14} aria-label="Needed:" />}
          {rule.label}
        </li>
      ))}
    </ul>
  );
}

