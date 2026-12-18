import { Copy as CopyIcon, Download, Flag, ScrollText, Image as ImageIcon } from 'lucide-react';
import { useEffect, useState } from 'react';
import { api, download, messageOf } from '../lib/api';
import { ago, day, shortenIds, status as statusLabel, when, words } from '../lib/format';
import type { RequestRow } from '../lib/requests';
import { ROLE_LABEL, ROLES } from '../lib/roles';
import { useLoad } from '../lib/useLoad';
import { Badge, Button, Card, Loaded, PageTitle, Problem, Select, Table, Tabs, TextArea } from '../ui/kit';
import { ActionModal } from '../ui/Modal';
import { useToast } from '../ui/Toast';
import { RequestTable } from './Requests';

type Tab = 'flags' | 'evidence' | 'duplicates' | 'log';

export function Audit() {
  const [tab, setTab] = useState<Tab>('flags');
  return (
    <>
      <PageTitle title="Audit" />
      <Tabs
        label="Audit"
        value={tab}
        onChange={setTab}
        tabs={[
          ['flags', 'Flags'],
          ['evidence', 'Evidence'],
          ['duplicates', 'Duplicates'],
          ['log', 'Audit log'],
        ]}
      />
      {tab === 'flags' && <Flags />}
      {tab === 'evidence' && <EvidenceQueue />}
      {tab === 'duplicates' && <Duplicates />}
      {tab === 'log' && <Log />}
    </>
  );
}

interface RiskFlag {
  id: string;
  severity: string;
  title: string;
  description: string;
  status: string;
  investigation_notes: string | null;
  created_at: string;
}

function Flags() {
  const [show, setShow] = useState('pending');
  const load = useLoad<{ flags: RiskFlag[] }>(`/audit/flags${show ? `?status=${show}` : ''}`);
  const toast = useToast();
  const [acting, setActing] = useState<{ flag: RiskFlag; clear: boolean } | null>(null);
  const [note, setNote] = useState('');
  const close = () => {
    setActing(null);
    setNote('');
  };
  return (
    <>
      <Select
        label="Show flags"
        hideLabel
        className="mb-4 w-52"
        value={show}
        onChange={(e) => setShow(e.target.value)}
        options={[
          ['pending', 'Open flags'],
          ['routed_tier4', 'Sent to Tier 4'],
          ['cleared_false_positive', 'Cleared'],
          ['', 'All flags'],
        ]}
      />
      <Loaded load={load} empty={{ when: (d) => d.flags.length === 0, icon: Flag, text: 'No flags here.' }}>
        {({ flags }) => (
          <div className="grid gap-5 lg:grid-cols-2">
            {flags.map((flag) => (
              <Card key={flag.id} className="flex flex-col">
                <div className="flex items-start justify-between gap-3">
                  <h2 className="font-semibold">{flag.title}</h2>
                  <Badge of={flag.status === 'pending' ? flag.severity : flag.status}>{flag.status === 'pending' ? words(flag.severity) : words(flag.status)}</Badge>
                </div>
                <p className="mt-2 grow text-muted">{flag.description}</p>
                {flag.investigation_notes && <p className="mt-3">“{flag.investigation_notes}”</p>}
                <div className="mt-5 flex flex-wrap items-center gap-2">
                  {flag.status === 'pending' && (
                    <>
                      <Button small onClick={() => setActing({ flag, clear: true })}>
                        Clear
                      </Button>
                      <Button small tone="quiet" onClick={() => setActing({ flag, clear: false })}>
                        Send to Tier 4
                      </Button>
                    </>
                  )}
                  <span className="ml-auto text-xs text-muted">{ago(flag.created_at)}</span>
                </div>
              </Card>
            ))}
          </div>
        )}
      </Loaded>
      {acting && (
        <ActionModal
          title={acting.clear ? 'Clear this flag?' : 'Send to the Tier 4 panel?'}
          action={acting.clear ? 'Clear flag' : 'Send to Tier 4'}
          disabled={acting.clear && note.trim().length === 0}
          onClose={close}
          onSubmit={async () => {
            await api(`/audit/flags/${acting.flag.id}/${acting.clear ? 'clear' : 'route-tier4'}`, {
              method: 'POST',
              body: acting.clear ? { note: note.trim() } : undefined,
            });
            toast(acting.clear ? 'Flag cleared' : 'Sent to Tier 4');
            close();
            await load.reload();
          }}
        >
          <p className="text-muted">{acting.flag.title}</p>
          {acting.clear && <TextArea label="Why is it a false alarm?" value={note} onChange={(e) => setNote(e.target.value)} maxLength={500} required />}
        </ActionModal>
      )}
    </>
  );
}

function EvidenceQueue() {
  const load = useLoad<{ requests: RequestRow[] }>('/console/requests?status=pending_check&type=pool&limit=100');
  return (
    <Card>
      <p className="mb-4 text-muted">Open a request to see its photo, then approve or reject it.</p>
      <Loaded load={load} empty={{ when: (d) => d.requests.length === 0, icon: ImageIcon, text: 'Nothing to check.' }}>
        {({ requests }) => <RequestTable rows={requests} />}
      </Loaded>
    </Card>
  );
}

interface Duplicate {
  id: string;
  hashedObjectId: string;
  objectType: string;
  firstFundedBy: string;
  firstFundedDate: string;
  duplicateAttemptDate: string;
  status: string;
}

function Duplicates() {
  const load = useLoad<{ items: Duplicate[] }>('/admin/dedup');
  return (
    <Card>
      <Loaded load={load} empty={{ when: (d) => d.items.length === 0, icon: CopyIcon, text: 'No duplicate bills found.' }}>
        {({ items }) => (
          <Table head={['Bill', 'Type', 'First paid by', 'First paid', 'Tried again', 'Status']}>
            {items.map((item) => (
              <tr key={item.id}>
                <td className="font-mono text-xs">{item.hashedObjectId.slice(0, 16)}</td>
                <td>{words(item.objectType)}</td>
                <td>{item.firstFundedBy}</td>
                <td className="whitespace-nowrap">{day(item.firstFundedDate)}</td>
                <td className="whitespace-nowrap">{day(item.duplicateAttemptDate)}</td>
                <td>
                  <Badge of={item.status}>{statusLabel(item.status)}</Badge>
                </td>
              </tr>
            ))}
          </Table>
        )}
      </Loaded>
    </Card>
  );
}

interface LogEntry {
  id: string;
  actor_role: string;
  actor_id: string | null;
  actor_name: string | null;
  action: string;
  target_display: string | null;
  created_at: string;
}
const LOG_PAGE = 50;

function Log() {
  const toast = useToast();
  const [role, setRole] = useState('');
  const [typed, setTyped] = useState('');
  const [search, setSearch] = useState('');
  useEffect(() => {
    const timer = setTimeout(() => setSearch(typed.trim()), 300);
    return () => clearTimeout(timer);
  }, [typed]);
  const query = new URLSearchParams({
    limit: String(LOG_PAGE),
    ...(role && { actor_role: role }),
    ...(search && { search }),
  }).toString();
  return (
    <Card>
      <div className="mb-4 flex flex-wrap items-center gap-3">
        <input
          type="search"
          aria-label="Search actions and people"
          placeholder="Search actions and people"
          value={typed}
          onChange={(e) => setTyped(e.target.value)}
          maxLength={80}
          className="h-11 min-w-52 grow rounded-2xl border border-line bg-fill px-4 focus:border-text/50 focus:outline-none focus-visible:ring-2 focus-visible:ring-accent"
        />
        <Select
          label="Role"
          hideLabel
          className="w-40"
          value={role}
          onChange={(e) => setRole(e.target.value)}
          options={[['', 'Any role'], ...ROLES.map((r) => [r, ROLE_LABEL[r]] as const), ['system', 'System']]}
        />
        <Button tone="quiet" icon={Download} onClick={() => download('/audit/export.csv', 'mutual-circle-audit-log.csv').catch((e) => toast(messageOf(e)))}>
          Export
        </Button>
      </div>
      <LogEntries key={query} query={query} />
    </Card>
  );
}

function LogEntries({ query }: { query: string }) {
  const load = useLoad<{ entries: LogEntry[] }>(`/audit/log?${query}`);
  const [more, setMore] = useState<{ entries: LogEntry[]; end: boolean }>({ entries: [], end: false });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  return (
    <Loaded load={load} empty={{ when: (d) => d.entries.length === 0, icon: ScrollText, text: 'No entries match.' }}>
      {({ entries }) => {
        const rows = [...entries, ...more.entries];
        const end = entries.length < LOG_PAGE || more.end;
        const loadMore = async () => {
          setBusy(true);
          setError(null);
          try {
            const next = await api<{ entries: LogEntry[] }>(`/audit/log?${query}&before=${encodeURIComponent(rows.at(-1)!.created_at)}`);
            setMore({ entries: [...more.entries, ...next.entries], end: next.entries.length < LOG_PAGE });
          } catch (problem) {
            setError(messageOf(problem));
          }
          setBusy(false);
        };
        return (
          <>
            <Table head={['When', 'Who', 'Role', 'Action', 'About']}>
              {rows.map((e) => (
                <tr key={e.id}>
                  <td className="whitespace-nowrap text-muted">{when(e.created_at)}</td>
                  <td className="whitespace-nowrap">{e.actor_name ?? e.actor_id ?? 'System'}</td>
                  <td>{words(e.actor_role)}</td>
                  <td className="min-w-64 break-words" title={e.action}>
                    {shortenIds(e.action)}
                  </td>
                  <td className="text-muted">{e.target_display ?? '–'}</td>
                </tr>
              ))}
            </Table>
            {error && <Problem>{error}</Problem>}
            {!end && (
              <Button tone="quiet" small busy={busy} onClick={loadMore} className="mt-4">
                Show more
              </Button>
            )}
          </>
        );
      }}
    </Loaded>
  );
}
