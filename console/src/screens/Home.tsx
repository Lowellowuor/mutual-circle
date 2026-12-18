import { ArrowRight, CircleCheck } from 'lucide-react';
import { NAV } from '../lib/roles';
import { Link } from '../lib/router';
import { useAccount } from '../lib/session';
import { useLoad } from '../lib/useLoad';
import { Card, Empty, Loaded, PageTitle } from '../ui/kit';

type Counts = Record<string, number>;
interface HomeData {
  audit?: Counts;
  fulfilment?: Counts;
  approvals?: Counts;
  enrolment?: Counts;
  admin?: Counts;
}
interface Item {
  count: number;
  text: [one: string, many: string];
  href: string;
}

/** What is waiting, most important first. Zero means nothing to do. */
function attention(data: HomeData): Item[] {
  const items: Item[] = [
    { count: data.approvals?.waiting ?? 0, text: ['payout needs your approval', 'payouts need your approval'], href: '/payouts' },
    { count: data.audit?.flags ?? 0, text: ['risk flag to review', 'risk flags to review'], href: '/audit' },
    { count: data.audit?.requests_to_check ?? 0, text: ['request to check', 'requests to check'], href: '/requests' },
    { count: data.fulfilment?.approved_to_finish ?? 0, text: ['approved payout to finish', 'approved payouts to finish'], href: '/payouts' },
    { count: data.fulfilment?.ready_to_pay ?? 0, text: ['verified request to pay', 'verified requests to pay'], href: '/payouts' },
    { count: data.fulfilment?.low_stock ?? 0, text: ['locker running low', 'lockers running low'], href: '/lockers' },
    { count: data.admin?.pending_invites ?? 0, text: ['invitation not accepted yet', 'invitations not accepted yet'], href: '/staff' },
  ];
  if (data.admin?.active_admins === 1) {
    items.push({ count: 1, text: ['active admin. Add a second, so nobody is locked out', ''], href: '/staff' });
  }
  return items.filter((item) => item.count > 0);
}

export function Home() {
  const account = useAccount();
  const load = useLoad<HomeData>('/console/home');
  return (
    <>
      <PageTitle title={`Hello, ${account.display_name.split(' ')[0]}`} note="What needs you today." />
      <Loaded load={load}>
        {(data) => {
          const items = attention(data);
          return (
            <div className="space-y-5">
              {items.length === 0 ? (
                <Card>
                  <Empty icon={CircleCheck}>Nothing is waiting for you.</Empty>
                </Card>
              ) : (
                <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
                  {items.map((item) => (
                    <Attention key={item.text[0]} item={item} />
                  ))}
                </div>
              )}
              {data.enrolment && (
                <Card className="flex flex-wrap gap-10">
                  <Figure value={data.enrolment.requests_today ?? 0} label="Requests today" />
                  <Figure value={data.enrolment.rate_limit_hits ?? 0} label="Over the daily limit" />
                </Card>
              )}
            </div>
          );
        }}
      </Loaded>
    </>
  );
}

function Attention({ item }: { item: Item }) {
  const Icon = NAV.find((n) => n.path === item.href)?.icon;
  return (
    <Link href={item.href} className="glass rise group flex flex-col rounded-card p-5 transition-transform duration-200 hover:-translate-y-0.5">
      <span className="flex items-center justify-between">
        <span className="grid size-11 place-items-center rounded-full bg-mint text-ink">{Icon && <Icon size={20} aria-hidden />}</span>
        <ArrowRight size={18} className="text-muted transition-transform group-hover:translate-x-1" aria-hidden />
      </span>
      <span className="mt-5 text-4xl font-semibold tracking-tight tabular-nums">{item.count}</span>
      <span className="mt-1 text-muted">{item.count === 1 ? item.text[0] : item.text[1]}</span>
    </Link>
  );
}

export function Figure({ value, label }: { value: string | number; label: string }) {
  return (
    <div>
      <p className="text-2xl font-semibold tracking-tight tabular-nums">{value}</p>
      <p className="text-[13px] text-muted">{label}</p>
    </div>
  );
}
