import { Inbox, Paperclip, Search } from 'lucide-react';
import { useEffect, useState } from 'react';
import { api, messageOf } from '../lib/api';
import { ago, category, money, shortId, status } from '../lib/format';
import type { RequestRow } from '../lib/requests';
import { hasRole } from '../lib/roles';
import { Link } from '../lib/router';
import { useAccount } from '../lib/session';
import { useLoad } from '../lib/useLoad';
import { Badge, Button, Card, Loaded, PageTitle, Problem, Select, Table } from '../ui/kit';

interface Page {
  requests: RequestRow[];
  has_more: boolean;
}

const STATUSES = [
  ['', 'Any status'], ['pending_check', 'To check'], ['pending_evidence', 'Waiting for photo'], ['verified', 'Verified'],
  ['submitted_to_partner', 'Paid to partner'], ['disbursing', 'Transfer in progress'], ['voucher_issued', 'Voucher issued'],
  ['fulfilled', 'Fulfilled'], ['collected', 'Collected'], ['rejected', 'Rejected'], ['withdrawn', 'Withdrawn'],
] as const;
const CATEGORIES = [
  ['', 'Any type'], ['utility', 'Electricity'], ['school_fee', 'School fees'], ['hospital_invoice', 'Hospital bill'], ['swap_bundle', 'Food bundle'],
] as const;
const TIERS = [['', 'Any tier'], ['1', 'Tier 1'], ['2', 'Tier 2'], ['3', 'Tier 3']] as const;

export function Requests() {
  const account = useAccount();
  // Auditors start on what they need to check, fulfilment on what is ready to pay.
  const [filters, setFilters] = useState({
    status: hasRole(account.roles, ['audit']) ? 'pending_check' : 'verified',
    category: '',
    tier: '',
    search: '',
  });
  const [typed, setTyped] = useState('');
  useEffect(() => {
    const timer = setTimeout(() => setFilters((f) => (f.search === typed ? f : { ...f, search: typed })), 300);
    return () => clearTimeout(timer);
  }, [typed]);
  const set = (key: 'status' | 'category' | 'tier') => (event: { target: { value: string } }) =>
    setFilters((f) => ({ ...f, [key]: event.target.value }));

  const query = new URLSearchParams(Object.entries(filters).filter(([, value]) => value)).toString();
  return (
    <>
      <PageTitle title="Requests" />
      <Card>
        <div className="mb-4 flex flex-wrap gap-3">
          <label className="relative min-w-52 grow">
            <span className="sr-only">Search by meter, invoice or request number</span>
            <Search size={16} className="absolute top-3.5 left-4 text-muted" aria-hidden />
            <input
              type="search"
              value={typed}
              onChange={(e) => setTyped(e.target.value)}
              placeholder="Meter, invoice or request number"
              className="h-11 w-full rounded-2xl border border-line bg-fill pr-4 pl-11 focus:border-text/50 focus:outline-none focus-visible:ring-2 focus-visible:ring-accent"
            />
          </label>
          <Select label="Status" hideLabel options={STATUSES} value={filters.status} onChange={set('status')} className="w-44" />
          <Select label="Type" hideLabel options={CATEGORIES} value={filters.category} onChange={set('category')} className="w-40" />
          <Select label="Tier" hideLabel options={TIERS} value={filters.tier} onChange={set('tier')} className="w-32" />
        </div>
        <RequestList key={query} query={query} />
      </Card>
    </>
  );
}

function RequestList({ query }: { query: string }) {
  const load = useLoad<Page>(`/console/requests?${query}`);
  const [more, setMore] = useState<Page | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  return (
    <Loaded load={load} empty={{ when: (d) => d.requests.length === 0, icon: Inbox, text: 'No requests match.' }}>
      {(first) => {
        const rows = [...first.requests, ...(more?.requests ?? [])];
        const loadMore = async () => {
          setBusy(true);
          setError(null);
          try {
            const next = await api<Page>(`/console/requests?${query}&before=${encodeURIComponent(rows.at(-1)!.created_at)}`);
            setMore({ requests: [...(more?.requests ?? []), ...next.requests], has_more: next.has_more });
          } catch (problem) {
            setError(messageOf(problem));
          }
          setBusy(false);
        };
        return (
          <>
            <RequestTable rows={rows} />
            {error && <Problem>{error}</Problem>}
            {(more ?? first).has_more && (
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

export function RequestTable({ rows }: { rows: RequestRow[] }) {
  return (
    <Table head={['Request', 'Type', 'Reference', 'Amount', 'Tier', 'Status', 'Received']}>
      {rows.map((r) => (
        <tr key={r.id}>
          <td>
            <Link href={`/requests/${r.id}`} className="font-semibold underline decoration-accent decoration-2 underline-offset-4">
              {shortId(r.id)}
            </Link>
          </td>
          <td>{category(r.category)}</td>
          <td className="text-muted">
            {r.reference ?? '–'}
            {r.has_evidence && <Paperclip size={13} className="ml-1.5 inline" aria-label="Has a photo" />}
          </td>
          <td className="font-medium whitespace-nowrap tabular-nums">{money(r.amount_pence)}</td>
          <td>{r.tier}</td>
          <td>
            <Badge of={r.status}>{status(r.status)}</Badge>
          </td>
          <td className="whitespace-nowrap text-muted">{ago(r.created_at)}</td>
        </tr>
      ))}
    </Table>
  );
}
