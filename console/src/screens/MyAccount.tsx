import { Laptop } from 'lucide-react';
import { useState, type FormEvent } from 'react';
import { api, messageOf } from '../lib/api';
import { ago, day, device } from '../lib/format';
import { passwordLooksStrong } from '../lib/password';
import { ROLE_LABEL, type Role } from '../lib/roles';
import { useSession } from '../lib/session';
import { useLoad } from '../lib/useLoad';
import { Badge, Button, Card, CodeField, Fact, Field, Loaded, PageTitle, Problem } from '../ui/kit';
import { ActionModal, Modal } from '../ui/Modal';
import { RecoveryCodes } from '../ui/RecoveryCodes';
import { useToast } from '../ui/Toast';
import { PasswordRules } from './AcceptInvite';

interface Me {
  display_name: string;
  email: string | null;
  phone: string | null;
  roles: Role[];
  password_changed_at: string;
  recovery_codes_left: number;
  sessions: { id: string; current: boolean; created_at: string; last_seen_at: string; ip_address: string | null; user_agent: string | null }[];
}

export function MyAccount() {
  const load = useLoad<Me>('/console/me');
  const { signOut } = useSession();
  const toast = useToast();
  const [leaving, setLeaving] = useState(false);

  const end = async (path: string, method: 'POST' | 'DELETE', message: string) => {
    try {
      await api(path, { method, body: method === 'POST' ? {} : undefined });
      toast(message);
      await load.reload();
    } catch (error) {
      toast(messageOf(error));
    }
  };

  return (
    <>
      <PageTitle title="My account" />
      <Loaded load={load}>
        {(me) => (
          <div className="grid items-start gap-5 xl:grid-cols-2">
            <div className="space-y-5">
              <Card>
                <dl className="grid gap-5 sm:grid-cols-2">
                  <Fact label="Name">{me.display_name}</Fact>
                  <Fact label="Role">{me.roles.map((r) => ROLE_LABEL[r]).join(', ')}</Fact>
                  <Fact label="Signs in with">{me.email ?? me.phone}</Fact>
                  <Fact label="Password changed">{day(me.password_changed_at)}</Fact>
                </dl>
              </Card>
              <RecoveryCard left={me.recovery_codes_left} onDone={load.reload} />
              <ChangePassword onDone={load.reload} />
            </div>
            <Card>
              <h2 className="mb-4 font-semibold">Where you are signed in</h2>
              <ul className="divide-y divide-line">
                {me.sessions.map((s) => (
                  <li key={s.id} className="flex items-center gap-4 py-3.5">
                    <span className="grid size-10 shrink-0 place-items-center rounded-full bg-mint text-ink">
                      <Laptop size={18} aria-hidden />
                    </span>
                    <span className="min-w-0 grow">
                      <span className="block truncate font-medium">{device(s.user_agent)}</span>
                      <span className="block text-xs text-muted">
                        {s.ip_address ?? 'Unknown address'} · {ago(s.last_seen_at)}
                      </span>
                    </span>
                    {s.current ? (
                      <Badge tone="good">This one</Badge>
                    ) : (
                      <Button small tone="quiet" onClick={() => end(`/console/me/sessions/${s.id}`, 'DELETE', 'Signed out there')}>
                        Sign out
                      </Button>
                    )}
                  </li>
                ))}
              </ul>
              <div className="mt-5 flex flex-wrap gap-2">
                <Button tone="quiet" disabled={me.sessions.length < 2} onClick={() => end('/console/me/sessions/sign-out', 'POST', 'Signed out everywhere else')}>
                  Sign out others
                </Button>
                <Button tone="danger" onClick={() => setLeaving(true)}>
                  Sign out everywhere
                </Button>
              </div>
            </Card>
          </div>
        )}
      </Loaded>
      {leaving && (
        <ActionModal title="Sign out everywhere?" action="Sign out everywhere" danger onClose={() => setLeaving(false)} onSubmit={() => signOut(true)}>
          <p className="text-muted">This includes the device you are using now.</p>
        </ActionModal>
      )}
    </>
  );
}

function ChangePassword({ onDone }: { onDone: () => Promise<void> }) {
  const toast = useToast();
  const [current, setCurrent] = useState('');
  const [next, setNext] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api('/console/me/password', { method: 'POST', body: { current_password: current, new_password: next } });
      setCurrent('');
      setNext('');
      toast('Password changed');
      await onDone();
    } catch (problem) {
      setError(messageOf(problem));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Card>
      <h2 className="mb-1 font-semibold">Change password</h2>
      <p className="mb-4 text-[13px] text-muted">Your other devices are signed out.</p>
      <form onSubmit={submit} className="space-y-4">
        <Field label="Current password" type="password" autoComplete="current-password" value={current} onChange={(e) => setCurrent(e.target.value)} required />
        <Field label="New password" type="password" autoComplete="new-password" value={next} onChange={(e) => setNext(e.target.value)} required />
        {next && <PasswordRules password={next} />}
        {error && <Problem>{error}</Problem>}
        <Button type="submit" busy={busy} disabled={!current || !passwordLooksStrong(next)}>
          Change password
        </Button>
      </form>
    </Card>
  );
}

function RecoveryCard({ left, onDone }: { left: number; onDone: () => Promise<void> }) {
  const [asking, setAsking] = useState(false);
  const [password, setPassword] = useState('');
  const [code, setCode] = useState('');
  const [codes, setCodes] = useState<string[] | null>(null);
  const close = () => {
    setAsking(false);
    setPassword('');
    setCode('');
  };
  const regenerate = async () => {
    try {
      const reply = await api<{ recovery_codes: string[] }>('/console/me/recovery-codes', {
        method: 'POST',
        body: { password, totp_code: code },
      });
      close();
      setCodes(reply.recovery_codes);
    } catch (error) {
      setCode('');
      throw error;
    }
  };
  return (
    <Card>
      <div className="mb-1 flex items-center justify-between gap-3">
        <h2 className="font-semibold">Recovery codes</h2>
        <Badge tone={left > 2 ? 'good' : 'wait'}>{left === 0 ? 'None left' : `${left} left`}</Badge>
      </div>
      <p className="mb-4 text-[13px] text-muted">
        Each one signs you in once without your authenticator. If you lose both, ask an admin to reset it.
      </p>
      <Button tone="quiet" onClick={() => setAsking(true)}>
        Make new codes
      </Button>
      {asking && (
        <ActionModal title="Make new recovery codes?" action="Make new codes" disabled={!password || code.length !== 6} onClose={close} onSubmit={regenerate}>
          <p className="text-muted">Your old codes stop working straight away.</p>
          <Field label="Password" type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} required />
          <CodeField value={code} onChange={setCode} />
          <p className="text-[13px] text-muted">If you just signed in, wait for the next code.</p>
        </ActionModal>
      )}
      {codes && (
        <Modal title="Save your new recovery codes">
          <p className="mb-4 text-muted">They are shown only now.</p>
          <RecoveryCodes
            codes={codes}
            onDone={() => {
              setCodes(null);
              void onDone();
            }}
          />
        </Modal>
      )}
    </Card>
  );
}
