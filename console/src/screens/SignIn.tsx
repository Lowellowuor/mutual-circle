import { ArrowLeft, ClockAlert, LockKeyhole, WifiOff, type LucideIcon } from 'lucide-react';
import { useState, type FormEvent, type ReactNode } from 'react';
import { ApiError, messageOf } from '../lib/api';
import { useSession } from '../lib/session';
import { Button, CodeField, Field, Logo, Problem } from '../ui/kit';

export function AuthCard({ title, note, children }: { title: string; note?: string; children: ReactNode }) {
  return (
    <main className="grid min-h-dvh place-items-center p-5">
      <div className="glass rise w-full max-w-[420px] rounded-[32px] p-8">
        <Logo size={56} />
        <h1 className="mt-5 text-2xl font-semibold tracking-tight">{title}</h1>
        {note && <p className="mt-1.5 text-muted">{note}</p>}
        <div className="mt-6">{children}</div>
      </div>
    </main>
  );
}

function Notice({ icon: Icon, title, note, action, onAction }: { icon: LucideIcon; title: string; note: string; action: string; onAction: () => void }) {
  return (
    <main className="grid min-h-dvh place-items-center p-5">
      <div className="glass rise w-full max-w-[420px] rounded-[32px] p-8 text-center">
        <span className="mx-auto grid size-16 place-items-center rounded-full bg-mint text-ink">
          <Icon size={28} aria-hidden />
        </span>
        <h1 className="mt-5 text-2xl font-semibold tracking-tight">{title}</h1>
        <p className="mt-2 mb-6 text-muted">{note}</p>
        <Button onClick={onAction} className="w-full">
          {action}
        </Button>
      </div>
    </main>
  );
}

export function Expired() {
  const { dismissExpired } = useSession();
  return (
    <Notice
      icon={ClockAlert}
      title="Your session has ended"
      note="Sessions close after 30 quiet minutes, after 12 hours, or when an admin ends them."
      action="Sign in again"
      onAction={dismissExpired}
    />
  );
}

export function Offline() {
  const { refresh } = useSession();
  return (
    <Notice
      icon={WifiOff}
      title="Cannot reach the server"
      note="Check your connection. Nothing you did has been lost."
      action="Try again"
      onAction={() => void refresh()}
    />
  );
}

type Factor = 'sms' | 'totp' | 'recovery';

export function SignIn() {
  const { requestSmsCode, signIn } = useSession();
  const [step, setStep] = useState<'details' | 'code' | 'locked'>('details');
  const [factor, setFactor] = useState<Factor>('sms');
  const [identifier, setIdentifier] = useState('');
  const [password, setPassword] = useState('');
  const [code, setCode] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const sendSms = async () => {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await requestSmsCode(identifier.trim(), password);
      setFactor('sms');
      setCode('');
      setStep('code');
      setNotice('If those details are right, a 6-digit code has been texted to your phone.');
    } catch (problem) {
      if (problem instanceof ApiError && problem.status === 429) {
        setPassword('');
        setStep('locked');
      } else {
        setError(messageOf(problem));
      }
    } finally {
      setBusy(false);
    }
  };

  // Password and code go to the server together, so a reply never says which was wrong.
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (step === 'details') {
      await sendSms();
      return;
    }
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const second =
        factor === 'recovery'
          ? { recovery_code: code.trim() }
          : factor === 'totp'
            ? { totp_code: code }
            : { sms_code: code };
      await signIn(identifier.trim(), password, second);
    } catch (problem) {
      setCode('');
      setBusy(false);
      if (problem instanceof ApiError && problem.status === 429) {
        setPassword('');
        setStep('locked');
      } else if (problem instanceof ApiError && problem.status === 401) {
        setError(
          factor === 'recovery'
            ? 'Your email, password or recovery code is not right. Each code works only once.'
            : factor === 'sms'
              ? 'Your phone, password or SMS code is not right. Request a new code if it expired.'
              : 'Your email, password or code is not right. Wait for a new code before trying again.',
        );
      } else {
        setError(messageOf(problem));
      }
    }
  };

  if (step === 'locked') {
    return (
      <Notice
        icon={LockKeyhole}
        title="Too many attempts"
        note="Signing in is locked for 15 minutes. If you have lost your phone and your recovery codes, ask an admin to reset it."
        action="Back to sign in"
        onAction={() => setStep('details')}
      />
    );
  }

  const switchFactor = (next: Factor) => {
    setFactor(next);
    setCode('');
    setError(null);
    setNotice(null);
  };

  const ready = step === 'details' || (factor === 'recovery' ? code.trim().length >= 16 : code.length === 6);
  const [title, note] =
    step === 'details'
      ? ['Staff console', 'Sign in with your phone number and password.']
      : factor === 'recovery'
        ? ['Use a recovery code', 'One of the ten codes you saved. It works once.']
        : factor === 'totp'
          ? ['Enter your code', 'Open your authenticator app for Mutual Circle.']
          : ['Enter SMS code', 'Enter the 6-digit code sent to your phone.'];

  return (
    <AuthCard title={title} note={note}>
      <form onSubmit={submit} className="space-y-4">
        {step === 'details' ? (
          <>
            <Field
              label="Phone number or email"
              value={identifier}
              onChange={(e) => setIdentifier(e.target.value)}
              autoComplete="username"
              autoCapitalize="none"
              spellCheck={false}
              autoFocus
              required
              minLength={3}
            />
            <Field
              label="Password"
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              autoComplete="current-password"
              required
            />
          </>
        ) : factor === 'recovery' ? (
          <Field
            label="Recovery code"
            value={code}
            onChange={(e) => setCode(e.target.value)}
            placeholder="XXXX-XXXX-XXXX-XXXX"
            autoComplete="off"
            autoCapitalize="characters"
            spellCheck={false}
            maxLength={40}
            autoFocus
          />
        ) : (
          <CodeField value={code} onChange={setCode} />
        )}
        {notice && <p className="text-[13px] text-muted">{notice}</p>}
        {error && <Problem>{error}</Problem>}
        <Button type="submit" busy={busy} disabled={!ready} className="w-full">
          {step === 'details' ? 'Send SMS code' : 'Sign in'}
        </Button>
        {step === 'code' && (
          <>
            {factor === 'sms' && (
              <Button tone="quiet" className="w-full" disabled={busy} onClick={() => void sendSms()}>
                Resend SMS code
              </Button>
            )}
            <Button tone="quiet" icon={ArrowLeft} className="w-full" onClick={() => setStep('details')}>
              Back
            </Button>
            <div className="flex flex-col gap-1">
              {factor !== 'sms' && (
                <button type="button" onClick={() => switchFactor('sms')} className="w-full rounded-full py-1 text-[13px] text-muted underline underline-offset-4 hover:text-text">
                  Use SMS code instead
                </button>
              )}
              {factor !== 'totp' && (
                <button type="button" onClick={() => switchFactor('totp')} className="w-full rounded-full py-1 text-[13px] text-muted underline underline-offset-4 hover:text-text">
                  Use your authenticator instead
                </button>
              )}
              {factor !== 'recovery' && (
                <button type="button" onClick={() => switchFactor('recovery')} className="w-full rounded-full py-1 text-[13px] text-muted underline underline-offset-4 hover:text-text">
                  Use a recovery code instead
                </button>
              )}
            </div>
          </>
        )}
      </form>
    </AuthCard>
  );
}
