import { Package } from 'lucide-react';
import { useLoad } from '../lib/useLoad';
import { Badge, Card, Loaded, PageTitle } from '../ui/kit';
import { Figure } from './Home';

interface Stock {
  location: string;
  bundleType: string;
  available: number;
  capacity: number;
  lowStockThreshold: number;
}
interface Depot {
  receivedUnits: number;
  qualityCheckedUnits: number;
  packedBundles: number;
  loadedLockerUnits: number;
}

export function Lockers() {
  const stock = useLoad<{ stocks: Stock[] }>('/admin/locker-stock');
  const depot = useLoad<Depot>('/admin/depot');
  return (
    <>
      <PageTitle title="Lockers and stock" />
      <div className="space-y-5">
        <Card>
          <h2 className="mb-4 font-semibold">Depot</h2>
          <Loaded load={depot}>
            {(d) => (
              <div className="grid grid-cols-2 gap-5 lg:grid-cols-4">
                <Figure value={d.receivedUnits} label="Received" />
                <Figure value={d.qualityCheckedUnits} label="Quality checked" />
                <Figure value={d.packedBundles} label="Bundles packed" />
                <Figure value={d.loadedLockerUnits} label="Loaded in lockers" />
              </div>
            )}
          </Loaded>
        </Card>
        <Loaded load={stock} empty={{ when: (d) => d.stocks.length === 0, icon: Package, text: 'No lockers are set up yet.' }}>
          {({ stocks }) => (
            <div className="grid gap-5 md:grid-cols-2 xl:grid-cols-3">
              {[...Map.groupBy(stocks, (s) => s.location)].map(([location, items]) => (
                <Card key={location}>
                  <h2 className="mb-4 font-semibold">{location}</h2>
                  <ul className="space-y-4">
                    {items.map((item) => (
                      <StockLine key={item.bundleType} item={item} />
                    ))}
                  </ul>
                </Card>
              ))}
            </div>
          )}
        </Loaded>
      </div>
    </>
  );
}

function StockLine({ item }: { item: Stock }) {
  const low = item.available <= item.lowStockThreshold;
  return (
    <li>
      <div className="mb-1.5 flex items-center justify-between gap-3">
        <span>{item.bundleType}</span>
        <span className="flex items-center gap-2 tabular-nums">
          {low && <Badge tone="wait">Low</Badge>}
          <span className="text-muted">
            <b className="font-semibold text-text">{item.available}</b> / {item.capacity}
          </span>
        </span>
      </div>
      <progress
        value={item.available}
        max={Math.max(item.capacity, 1)}
        aria-label={`${item.bundleType} in stock`}
        className={
          'h-2 w-full overflow-hidden rounded-full [&::-webkit-progress-bar]:bg-text/8 [&::-webkit-progress-value]:rounded-full ' +
          (low
            ? '[&::-moz-progress-bar]:bg-warn [&::-webkit-progress-value]:bg-warn'
            : '[&::-moz-progress-bar]:bg-accent [&::-webkit-progress-value]:bg-accent')
        }
      />
    </li>
  );
}
