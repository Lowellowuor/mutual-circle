import { LoaderCircle, TriangleAlert, type LucideIcon } from 'lucide-react';
import type { ButtonHTMLAttributes, InputHTMLAttributes, ReactNode, SelectHTMLAttributes, TextareaHTMLAttributes } from 'react';
import { useId } from 'react';

export const cx = (...parts: (string | false | null | undefined)[]) => parts.filter(Boolean).join(' ');

export function Logo({ size = 44 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 100 100" role="img" aria-label="Mutual Circle">
      <circle cx="50" cy="50" r="49" fill="var(--glass)" stroke="var(--glass-edge)" />
      <circle cx="38" cy="50" r="21.5" fill="#2DE62D" />
      <circle cx="62" cy="50" r="21.5" fill="#A0EBA0" fillOpacity=".7" />
      <g fill="none" stroke="var(--text)" strokeWidth="4">
        <circle cx="62" cy="50" r="21.5" />
        <circle cx="38" cy="50" r="21.5" />
      </g>
    </svg>
  );
}

export function Card({ children, className }: { children: ReactNode; className?: string }) {
  return <section className={cx('glass rise rounded-card p-5', className)}>{children}</section>;
}

type Tone = 'primary' | 'quiet' | 'danger';
const TONES: Record<Tone, string> = {
  primary: 'bg-accent text-ink hover:bg-vivid',
  quiet: 'bg-fill text-text border border-line hover:border-text/40',
  danger: 'bg-fill text-danger border border-danger/40 hover:border-danger',
};

export function Button({
  tone = 'primary',
  busy,
  icon: Icon,
  small,
  className,
  children,
  disabled,
  ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & { tone?: Tone; busy?: boolean; icon?: LucideIcon; small?: boolean }) {
  return (
    <button
      type="button"
      disabled={disabled || busy}
      aria-busy={busy}
      className={cx(
        'inline-flex shrink-0 items-center justify-center gap-2 rounded-full font-semibold whitespace-nowrap transition duration-200 active:scale-[0.98] disabled:cursor-not-allowed disabled:opacity-50',
        small ? 'h-9 px-4 text-[13px]' : 'h-11 px-6 text-sm',
        TONES[tone],
        className,
      )}
      {...rest}
    >
      {busy ? <LoaderCircle size={16} className="animate-spin" /> : Icon && <Icon size={16} aria-hidden />}
      {children}
    </button>
  );
}

const CONTROL =
  'w-full rounded-2xl border border-line bg-fill px-4 text-sm text-text placeholder:text-muted/70 transition focus:border-text/50 focus:outline-none focus-visible:ring-2 focus-visible:ring-accent';

interface FieldProps {
  label: string;
  hint?: string;
}

export function Field({ label, hint, className, ...rest }: InputHTMLAttributes<HTMLInputElement> & FieldProps) {
  const id = useId();
  return (
    <div className={className}>
      <label htmlFor={id} className="mb-1.5 block text-[13px] font-medium">
        {label}
      </label>
      <input id={id} aria-describedby={hint ? `${id}-hint` : undefined} className={cx(CONTROL, 'h-11')} {...rest} />
      {hint && (
        <p id={`${id}-hint`} className="mt-1 text-xs text-muted">
          {hint}
        </p>
      )}
    </div>
  );
}

export function TextArea({ label, hint, ...rest }: TextareaHTMLAttributes<HTMLTextAreaElement> & FieldProps) {
  const id = useId();
  return (
    <div>
      <label htmlFor={id} className="mb-1.5 block text-[13px] font-medium">
        {label}
      </label>
      <textarea id={id} rows={3} className={cx(CONTROL, 'py-3')} {...rest} />
      {hint && <p className="mt-1 text-xs text-muted">{hint}</p>}
    </div>
  );
}

export function Select({
  label,
  hideLabel,
  options,
  className,
  ...rest
}: SelectHTMLAttributes<HTMLSelectElement> & {
  label: string;
  hideLabel?: boolean;
  options: readonly (readonly [value: string, label: string])[];
}) {
  const id = useId();
  return (
    <div className={className}>
      <label htmlFor={id} className={hideLabel ? 'sr-only' : 'mb-1.5 block text-[13px] font-medium'}>
        {label}
      </label>
      <select id={id} className={cx(CONTROL, 'h-11 [&>option]:bg-page')} {...rest}>
        {options.map(([value, text]) => (
          <option key={value} value={value}>
            {text}
          </option>
        ))}
      </select>
    </div>
  );
}

/** Six digits from an authenticator app. */
export function CodeField({ value, onChange, label = 'Authenticator code' }: { value: string; onChange: (code: string) => void; label?: string }) {
  const id = useId();
  return (
    <div>
      <label htmlFor={id} className="mb-1.5 block text-[13px] font-medium">
        {label}
      </label>
      <input
        id={id}
        value={value}
        onChange={(e) => onChange(e.target.value.replace(/\D/g, '').slice(0, 6))}
        inputMode="numeric"
        autoComplete="one-time-code"
        placeholder="000000"
        autoFocus
        className={cx(CONTROL, 'h-14 text-center text-2xl font-semibold tracking-[0.4em] tabular-nums')}
      />
    </div>
  );
}

type BadgeTone = 'good' | 'wait' | 'bad' | 'plain';
const BADGES: Record<BadgeTone, string> = {
  good: 'bg-accent/25 text-text',
  wait: 'bg-warn/15 text-warn',
  bad: 'bg-danger/12 text-danger',
  plain: 'bg-text/8 text-muted',
};
const STATUS_TONE: Record<string, BadgeTone> = {
  verified: 'good', fulfilled: 'good', collected: 'good', approved: 'good', active: 'good', paid: 'good',
  cleared_false_positive: 'good',
  pending: 'wait', pending_check: 'wait', pending_evidence: 'wait', invited: 'wait', disbursing: 'wait', processing: 'wait',
  rejected: 'bad', suspended: 'bad', failed: 'bad', reversed: 'bad', routed_tier4: 'bad', high: 'bad', blocked: 'bad',
};

export function Badge({ children, tone, of }: { children: ReactNode; tone?: BadgeTone; of?: string }) {
  return (
    <span
      className={cx(
        'inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-medium whitespace-nowrap',
        BADGES[tone ?? STATUS_TONE[of ?? ''] ?? 'plain'],
      )}
    >
      {children}
    </span>
  );
}

export function Problem({ children, onRetry }: { children: ReactNode; onRetry?: () => void }) {
  return (
    <div role="alert" className="flex items-center gap-3 rounded-2xl border border-danger/30 bg-danger/8 px-4 py-3 text-[13px]">
      <TriangleAlert size={16} className="shrink-0 text-danger" aria-hidden />
      <span className="grow">{children}</span>
      {onRetry && (
        <Button tone="quiet" small onClick={onRetry}>
          Try again
        </Button>
      )}
    </div>
  );
}

export function Empty({ icon: Icon, children }: { icon: LucideIcon; children: ReactNode }) {
  return (
    <div className="flex flex-col items-center gap-3 py-12 text-center text-muted">
      <span className="grid size-12 place-items-center rounded-full bg-mint text-ink">
        <Icon size={22} aria-hidden />
      </span>
      <p>{children}</p>
    </div>
  );
}

export function Skeleton({ rows = 4 }: { rows?: number }) {
  return (
    <div role="status" aria-label="Loading" className="space-y-3 py-1">
      {Array.from({ length: rows }, (_, i) => (
        <div key={i} className="h-12 animate-pulse rounded-2xl bg-text/6" />
      ))}
    </div>
  );
}

/** Loading, failed, empty or ready: the same four states everywhere. */
export function Loaded<T>({
  load,
  empty,
  children,
}: {
  load: { data: T | null; error: string | null; reload: () => void };
  empty?: { when: (data: T) => boolean; icon: LucideIcon; text: string };
  children: (data: T) => ReactNode;
}) {
  if (load.error) return <Problem onRetry={load.reload}>{load.error}</Problem>;
  if (load.data === null) return <Skeleton />;
  if (empty?.when(load.data)) return <Empty icon={empty.icon}>{empty.text}</Empty>;
  return <>{children(load.data)}</>;
}

export function PageTitle({ title, note, children }: { title: string; note?: string; children?: ReactNode }) {
  return (
    <header className="mb-6 flex flex-wrap items-end justify-between gap-4">
      <div>
        <h1 className="text-[28px] leading-tight font-semibold tracking-tight">{title}</h1>
        {note && <p className="mt-1 text-muted">{note}</p>}
      </div>
      {children && <div className="flex flex-wrap items-center gap-2">{children}</div>}
    </header>
  );
}

export function Tabs<T extends string>({
  value,
  onChange,
  tabs,
  label,
}: {
  value: T;
  onChange: (value: T) => void;
  tabs: readonly (readonly [value: T, label: string, count?: number])[];
  label: string;
}) {
  return (
    <div role="tablist" aria-label={label} className="glass mb-5 inline-flex max-w-full gap-1 overflow-x-auto rounded-full p-1">
      {tabs.map(([key, text, count]) => (
        <button
          key={key}
          type="button"
          role="tab"
          aria-selected={key === value}
          onClick={() => onChange(key)}
          className={cx(
            'h-9 shrink-0 rounded-full px-4 text-[13px] font-medium transition duration-200',
            key === value ? 'bg-accent text-ink' : 'text-muted hover:text-text',
          )}
        >
          {text}
          {!!count && <span className="ml-1.5 tabular-nums opacity-70">{count}</span>}
        </button>
      ))}
    </div>
  );
}

export function Table({ head, children }: { head: readonly string[]; children: ReactNode }) {
  return (
    <div className="-mx-2 overflow-x-auto">
      <table className="w-full border-collapse text-left text-[13.5px]">
        <thead>
          <tr className="text-xs text-muted">
            {head.map((text, i) => (
              <th key={text || i} scope="col" className="px-3 pb-2 font-medium whitespace-nowrap">
                {text || <span className="sr-only">Actions</span>}
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="[&>tr]:border-t [&>tr]:border-line [&>tr]:transition-colors [&>tr:hover]:bg-text/3 [&_td]:px-3 [&_td]:py-3">
          {children}
        </tbody>
      </table>
    </div>
  );
}

export function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div>
      <dt className="text-xs text-muted">{label}</dt>
      <dd className="mt-0.5 font-medium break-words">{children}</dd>
    </div>
  );
}
