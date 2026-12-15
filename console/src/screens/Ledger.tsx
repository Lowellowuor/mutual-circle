import { BookOpenCheck, CircleCheck, Download, TriangleAlert } from 'lucide-react';
import { useState } from 'react';
import { download, messageOf } from '../lib/api';
import { category, money, when, words } from '../lib/format';
import { useLoad } from '../lib/useLoad';
import { Button, Card, Empty, Loaded, PageTitle, Table } from '../ui/kit';
import { useToast } from '../ui/Toast';
import { Figure } from './Home';

interface LedgerData {
  reconciliation: {
    reconciled: boolean;
    total_pence: number;
    balances_pence: Record<string, number>;
    cash_pence: number;
    donations_in_pence: number;
    fulfilments_out_pence: number;
    cash_delta_pence: number;
    pledges_reserved_pence: number;
    pledges_matched_pence: number;
  };
  entries: { id: string; category: string; amount_pence: number; entry_hash_prefix: string; created_at: string }[];
  has_more: boolean;
  latest_anchor: { entry_count: number; anchored_at: string } | null;
}
const PAGE = 50;

export function Ledger() {
  const [offset, setOffset] = useState(0);
  const load = useLoad<LedgerData>(`/console/ledger?limit=${PAGE}&offset=${offset}`);
  const toast = useToast();
  const exportCsv = () =>
    download('/admin/reconcile/export', 'mutual-circle-reconciliation.csv').catch((error) => toast(messageOf(error)));
  return (
    <>
      <PageTitle title="Ledger" note="Read only.">
        <Button tone="quiet" icon={Download} onClick={exportCsv}>
          Export postings
        </Button>
      </PageTitle>
      <Loaded load={load}>
        {({ reconciliation: r, entries, has_more, latest_anchor }) => (
          <div className="space-y-5">
            <Card>
              <p className="mb-5 flex items-center gap-2.5 font-semibold">
                {r.reconciled ? <CircleCheck size={20} className="text-vivid" aria-hidden /> : <TriangleAlert size={20} className="text-danger" aria-hidden />}
                {r.reconciled ? 'The books balance' : `The books are out by ${money(r.total_pence)}`}
              </p>
              <div className="grid grid-cols-2 gap-5 lg:grid-cols-5">
                <Figure value={money(r.cash_pence)} label="Cash" />
                <Figure value={money(r.donations_in_pence)} label="Donations in" />
                <Figure value={money(r.fulfilments_out_pence)} label="Paid out" />
                <Figure value={money(r.pledges_reserved_pence)} label="Pledges waiting" />
                <Figure value={money(r.pledges_matched_pence)} label="Pledges matched" />
              </div>
              <details className="mt-5 text-[13px]">
                <summary className="cursor-pointer text-muted">Account balances</summary>
                <dl className="mt-3 grid gap-x-10 gap-y-1.5 sm:grid-cols-2">
                  {Object.entries(r.balances_pence).map(([code, balance]) => (
                    <div key={code} className="flex justify-between gap-4">
                      <dt className="text-muted">{words(code.toLowerCase())}</dt>
                      <dd className="tabular-nums">{money(balance)}</dd>
                    </div>
                  ))}
                </dl>
              </details>
            </Card>
            <Card>
              <div className="mb-4 flex flex-wrap items-baseline justify-between gap-2">
                <h2 className="font-semibold">Entries</h2>
                <p className="text-[13px] text-muted">
                  {latest_anchor ? `Last anchored ${when(latest_anchor.anchored_at)}, ${latest_anchor.entry_count} entries` : 'Not anchored yet'}
                </p>
              </div>
              {entries.length === 0 ? (
                <Empty icon={BookOpenCheck}>No entries yet.</Empty>
              ) : (
                <Table head={['When', 'Type', 'Amount', 'Entry hash']}>
                  {entries.map((e) => (
                    <tr key={e.id}>
                      <td className="whitespace-nowrap">{when(e.created_at)}</td>
                      <td>{category(e.category)}</td>
                      <td className="font-medium tabular-nums">{money(e.amount_pence)}</td>
                      <td className="font-mono text-xs text-muted">{e.entry_hash_prefix}</td>
                    </tr>
                  ))}
                </Table>
              )}
              {(offset > 0 || has_more) && (
                <div className="mt-4 flex gap-2">
                  <Button tone="quiet" small disabled={offset === 0} onClick={() => setOffset(offset - PAGE)}>
                    Newer
                  </Button>
                  <Button tone="quiet" small disabled={!has_more} onClick={() => setOffset(offset + PAGE)}>
                    Older
                  </Button>
                </div>
              )}
            </Card>
          </div>
        )}
      </Loaded>
    </>
  );
}
