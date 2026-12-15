import { Ellipsis, MailPlus, UserRoundPlus, UsersRound } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { api } from '../lib/api';
import { ago, when, words } from '../lib/format';
import { ROLE_HINT, ROLE_LABEL, ROLES, type Role, type WorkingRole } from '../lib/roles';
import { useAccount, useSession } from '../lib/session';
import { useLoad } from '../lib/useLoad';
import { Badge, Button, Card, Field, Loaded, PageTitle, Select, Table } from '../ui/kit';
import { LinkModal } from '../ui/CopyLink';
import { ActionModal } from '../ui/Modal';
import { useToast } from '../ui/Toast';

interface Person {
  id: string;
  display_name: string;
  email: string | null;
  phone: string | null;
  roles: Role[];
  status: 'invited' | 'active' | 'suspended' | 'removed';
  totp_enabled: boolean;
  last_login_at: string | null;
  link: { purpose: 'invite' | 'totp_reset'; expires_at: string; expired: boolean } | null;
}
interface NewLink {
  link: string;
  expires_at: string;
}
type Action = 'resend' | 'cancel' | 'role' | 'suspend' | 'reactivate' | 'remove' | 'reset';

const ACTIONS: Record<Exclude<Action, 'role'>, { path: string; label: string; title: (name: string) => string; text: string; danger?: boolean; done: string }> = {
  resend: { path: 'invite/resend', label: 'New invite link', title: (n) => `New link for ${n}?`, text: 'The old link stops working straight away.', done: 'New link ready' },
  cancel: { path: 'invite/cancel', label: 'Cancel invite', title: (n) => `Cancel the invite for ${n}?`, text: 'Their link stops working straight away.', danger: true, done: 'Invite cancelled' },
  suspend: { path: 'suspend', label: 'Suspend', title: (n) => `Suspend ${n}?`, text: 'They are signed out everywhere and cannot sign in until you reactivate them.', danger: true, done: 'Suspended' },
  reactivate: { path: 'reactivate', label: 'Reactivate', title: (n) => `Reactivate ${n}?`, text: 'They can sign in again with the same password and authenticator.', done: 'Reactivated' },
  remove: { path: 'remove', label: 'Remove', title: (n) => `Remove ${n}?`, text: 'They are signed out everywhere for good. Their past actions stay in the audit log.', danger: true, done: 'Removed' },
  reset: { path: 'reset-authenticator', label: 'Reset authenticator', title: (n) => `Reset the authenticator for ${n}?`, text: 'They are signed out everywhere. You get a link for them to set up a new one. Check it is really them first.', done: 'Authenticator reset' },
};
const MENU: Record<Person['status'], Action[]> = {
  invited: ['resend', 'cancel', 'role'],
  active: ['role', 'reset', 'suspend', 'remove'],
  suspended: ['reactivate', 'role', 'remove'],
  removed: [],
};

export function Staff() {
  const me = useAccount();
  const { refresh } = useSession();
  const toast = useToast();
  const load = useLoad<{ staff: Person[] }>('/console/staff');
  const [inviting, setInviting] = useState(false);
  const [acting, setActing] = useState<{ person: Person; action: Action } | null>(null);
  const [link, setLink] = useState<(NewLink & { name: string }) | null>(null);

  const people = load.data?.staff ?? [];
  const invited = people.filter((p) => p.status === 'invited');
  const team = people.filter((p) => p.status === 'active' || p.status === 'suspended');
  const removed = people.filter((p) => p.status === 'removed');

  return (
    <>
      <PageTitle title="Staff">
        <Button icon={UserRoundPlus} onClick={() => setInviting(true)}>
          Invite
        </Button>
      </PageTitle>
      <Loaded load={load}>
        {() => (
          <div className="space-y-5">
            {invited.length > 0 && (
              <Card>
                <h2 className="mb-4 flex items-center gap-2 font-semibold">
                  <MailPlus size={18} aria-hidden /> Pending invites
                </h2>
                <Table head={['Name', 'Role', 'Link', '']}>
                  {invited.map((p) => (
                    <tr key={p.id}>
                      <Name person={p} />
                      <td>{p.roles.map((r) => ROLE_LABEL[r]).join(', ')}</td>
                      <td className="text-muted">
                        {p.link && !p.link.expired ? `Works until ${when(p.link.expires_at)}` : <Badge tone="bad">Expired</Badge>}
                      </td>
                      <td className="text-right">
                        <Menu person={p} isMe={false} onPick={(action) => setActing({ person: p, action })} />
                      </td>
                    </tr>
                  ))}
                </Table>
              </Card>
            )}
            <Card>
              <h2 className="mb-4 flex items-center gap-2 font-semibold">
                <UsersRound size={18} aria-hidden /> Team
              </h2>
              <Table head={['Name', 'Role', 'Status', 'Last sign-in', '']}>
                {team.map((p) => (
                  <tr key={p.id}>
                    <Name person={p} isMe={p.id === me.id} />
                    <td>{p.roles.map((r) => ROLE_LABEL[r]).join(', ')}</td>
                    <td>
                      {p.status === 'active' && !p.totp_enabled ? <Badge tone="wait">Needs authenticator</Badge> : <Badge of={p.status}>{words(p.status)}</Badge>}
                    </td>
                    <td className="text-muted">{p.last_login_at ? ago(p.last_login_at) : 'Never'}</td>
                    <td className="text-right">
                      <Menu person={p} isMe={p.id === me.id} onPick={(action) => setActing({ person: p, action })} />
                    </td>
                  </tr>
                ))}
              </Table>
            </Card>
            {removed.length > 0 && (
              <details className="px-2 text-muted">
                <summary className="cursor-pointer text-[13px]">Removed ({removed.length})</summary>
                <ul className="mt-2 space-y-1 text-[13px]">
                  {removed.map((p) => (
                    <li key={p.id}>
                      {p.display_name}, {p.email ?? p.phone}
                    </li>
                  ))}
                </ul>
              </details>
            )}
          </div>
        )}
      </Loaded>

      {inviting && (
        <InviteModal
          onClose={() => setInviting(false)}
          onDone={async (created) => {
            setInviting(false);
            setLink(created);
            await load.reload();
          }}
        />
      )}
      {acting?.action === 'role' && (
        <RoleModal
          person={acting.person}
          onClose={() => setActing(null)}
          onDone={async () => {
            const changedMe = acting.person.id === me.id;
            setActing(null);
            toast('Role changed');
            if (changedMe) await refresh();
            else await load.reload();
          }}
        />
      )}
      {acting && acting.action !== 'role' && (
        <ConfirmModal
          person={acting.person}
          action={acting.action}
          onClose={() => setActing(null)}
          onDone={async (reply) => {
            const { person, action } = acting;
            setActing(null);
            if (reply.link) setLink({ name: person.display_name, link: reply.link, expires_at: reply.expires_at });
            else toast(`${person.display_name}: ${ACTIONS[action as keyof typeof ACTIONS].done.toLowerCase()}`);
            await load.reload();
          }}
        />
      )}
      {link && <LinkModal name={link.name} link={link.link} expiresAt={link.expires_at} onClose={() => setLink(null)} />}
    </>
  );
}

function Name({ person, isMe }: { person: Person; isMe?: boolean }) {
  return (
    <td>
      <span className="font-medium">{person.display_name}</span>
      {isMe && <span className="text-muted"> (you)</span>}
      <span className="block text-xs text-muted">{person.email ?? person.phone}</span>
    </td>
  );
}

function Menu({ person, isMe, onPick }: { person: Person; isMe: boolean; onPick: (action: Action) => void }) {
  const [at, setAt] = useState<{ top: number; right: number } | null>(null);
  const button = useRef<HTMLButtonElement>(null);
  const list = useRef<HTMLDivElement>(null);
  const open = at !== null;

  useEffect(() => {
    if (!open) return;
    list.current?.querySelector('button')?.focus();
    const close = (event: Event) => {
      if (event instanceof KeyboardEvent && event.key !== 'Escape') return;
      if (event.type === 'pointerdown' && list.current?.contains(event.target as Node)) return;
      setAt(null);
      if (event instanceof KeyboardEvent) button.current?.focus();
    };
    const events = ['pointerdown', 'keydown', 'scroll', 'resize'] as const;
    for (const name of events) window.addEventListener(name, close, true);
    return () => {
      for (const name of events) window.removeEventListener(name, close, true);
    };
  }, [open]);

  const toggle = () => {
    const box = button.current?.getBoundingClientRect();
    setAt(open || !box ? null : { top: Math.min(box.bottom + 6, window.innerHeight - 210), right: window.innerWidth - box.right });
  };
  // You cannot reset your own authenticator: another admin has to check it is you.
  const actions = MENU[person.status].filter((a) => !(isMe && a === 'reset'));
  return (
    <>
      <button
        ref={button}
        type="button"
        aria-label={`Actions for ${person.display_name}`}
        aria-expanded={open}
        onClick={toggle}
        className="rounded-full p-2 text-muted transition-colors hover:bg-text/5 hover:text-text"
      >
        <Ellipsis size={18} aria-hidden />
      </button>
      {/* Outside the card: its blur would otherwise become the menu's frame of reference. */}
      {at &&
        createPortal(
        <div ref={list} style={at} className="glass-solid fixed z-40 min-w-52 rounded-3xl p-2 text-left">
          {actions.map((action) => {
            const danger = action !== 'role' && ACTIONS[action].danger;
            return (
              <button
                key={action}
                type="button"
                onClick={() => {
                  setAt(null);
                  onPick(action);
                }}
                className={`block w-full rounded-2xl px-4 py-2.5 text-left text-sm transition-colors hover:bg-text/5 ${danger ? 'text-danger' : ''}`}
              >
                {action === 'role' ? 'Change role' : ACTIONS[action].label}
              </button>
            );
          })}
        </div>,
          document.body,
        )}
    </>
  );
}

function ConfirmModal({ person, action, onClose, onDone }: { person: Person; action: Exclude<Action, 'role'>; onClose: () => void; onDone: (reply: NewLink) => Promise<void> }) {
  const { path, title, text, label, danger } = ACTIONS[action];
  return (
    <ActionModal
      title={title(person.display_name)}
      action={label}
      danger={danger}
      onClose={onClose}
      onSubmit={async () => onDone(await api<NewLink>(`/console/staff/${person.id}/${path}`, { method: 'POST' }))}
    >
      <p className="text-muted">{text}</p>
    </ActionModal>
  );
}

/** One working role, plus admin if wanted. The server holds the same rule. */
function useRoles(initial: Role[]) {
  const [working, setWorking] = useState<WorkingRole | ''>((initial.find((r) => r !== 'admin') as WorkingRole | undefined) ?? '');
  const [admin, setAdmin] = useState(initial.includes('admin'));
  const roles: Role[] = [...(admin ? (['admin'] as const) : []), ...(working ? [working] : [])];
  const fields = (
    <>
      <Select
        label="Work"
        value={working}
        onChange={(e) => setWorking(e.target.value as WorkingRole | '')}
        options={[['', 'None'], ...ROLES.filter((r) => r !== 'admin').map((r) => [r, ROLE_LABEL[r]] as const)]}
      />
      {working && <p className="text-[13px] text-muted">{ROLE_HINT[working]}</p>}
      <div>
        <label className="flex items-center gap-3 font-medium">
          <input type="checkbox" checked={admin} onChange={(e) => setAdmin(e.target.checked)} className="size-5 accent-vivid" />
          Also an admin
        </label>
        <p className="mt-1 text-[13px] text-muted">{ROLE_HINT.admin}</p>
      </div>
    </>
  );
  return { roles, fields };
}

function RoleModal({ person, onClose, onDone }: { person: Person; onClose: () => void; onDone: () => Promise<void> }) {
  const { roles, fields } = useRoles(person.roles);
  return (
    <ActionModal
      title={`Role for ${person.display_name}`}
      action="Save"
      disabled={roles.length === 0}
      onClose={onClose}
      onSubmit={async () => {
        await api(`/console/staff/${person.id}/roles`, { method: 'PATCH', body: { roles } });
        await onDone();
      }}
    >
      {fields}
    </ActionModal>
  );
}

function InviteModal({ onClose, onDone }: { onClose: () => void; onDone: (link: NewLink & { name: string }) => Promise<void> }) {
  const [name, setName] = useState('');
  const [contact, setContact] = useState('');
  const { roles, fields } = useRoles(['fulfilment']);
  return (
    <ActionModal
      title="Invite someone"
      action="Create invite"
      disabled={name.trim().length < 2 || contact.trim().length < 5 || roles.length === 0}
      onClose={onClose}
      onSubmit={async () => {
        const to = contact.trim();
        const reply = await api<NewLink>('/console/staff/invites', {
          method: 'POST',
          body: { display_name: name.trim(), [to.includes('@') ? 'email' : 'phone']: to, roles },
        });
        await onDone({ ...reply, name: name.trim() });
      }}
    >
      <Field label="Name" value={name} onChange={(e) => setName(e.target.value)} maxLength={100} autoComplete="off" required />
      <Field label="Email or phone" value={contact} onChange={(e) => setContact(e.target.value)} maxLength={254} autoComplete="off" autoCapitalize="none" hint="They sign in with this." required />
      {fields}
    </ActionModal>
  );
}
