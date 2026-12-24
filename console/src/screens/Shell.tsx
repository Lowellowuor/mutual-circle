import { CircleUserRound, KeyRound, LogOut, Moon, Sun } from 'lucide-react';
import { motion } from 'motion/react';
import { useEffect } from 'react';
import { messageOf } from '../lib/api';
import { canOpen, landingPath, ROLE_LABEL, rolesFor, visibleNav } from '../lib/roles';
import { Link, navigate } from '../lib/router';
import { useSession, type Account } from '../lib/session';
import { Button, cx, Empty, Logo } from '../ui/kit';
import { useToast } from '../ui/Toast';
import { Audit } from './Audit';
import { Home } from './Home';
import { Ledger } from './Ledger';
import { Lockers } from './Lockers';
import { MyAccount } from './MyAccount';
import { Payouts } from './Payouts';
import { RequestDetail } from './RequestDetail';
import { Requests } from './Requests';
import { Staff } from './Staff';

export function Shell({ account, path, theme, onToggleTheme }: { account: Account; path: string; theme: 'light' | 'dark'; onToggleTheme: () => void }) {
  const { signOut } = useSession();
  const toast = useToast();
  const landedKey = `mc-landed:${account.display_name}`;
  const leave = () => {
    sessionStorage.removeItem(landedKey);
    return signOut().catch((error) => toast(messageOf(error)));
  };
  const isCurrent = (href: string) => (href === '/' ? path === '/' : path === href || path.startsWith(`${href}/`));
  const ThemeIcon = theme === 'dark' ? Sun : Moon;

  // Once per sign-in, send each role to the page it works in. Home stays one click away.
  useEffect(() => {
    if (path !== '/' || sessionStorage.getItem(landedKey)) return;
    sessionStorage.setItem(landedKey, '1');
    const target = landingPath(account.roles);
    if (target !== '/') navigate(target, { replace: true });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return (
    <div className="mx-auto flex min-h-dvh max-w-[1440px] gap-6 p-4 lg:p-6">
      <nav
        aria-label="Main"
        className="glass sticky top-4 flex h-[calc(100dvh-2rem)] w-[76px] shrink-0 flex-col rounded-card p-3 lg:top-6 lg:h-[calc(100dvh-3rem)] lg:w-60 lg:p-4"
      >
        <Link href="/" className="mb-6 flex items-center justify-center gap-3 rounded-2xl p-1 lg:justify-start">
          <Logo size={40} />
          <span className="hidden leading-tight font-semibold lg:block">
            Mutual Circle
            <span className="block text-xs font-normal text-muted">Console</span>
          </span>
        </Link>
        <ul className="flex grow flex-col gap-1 overflow-y-auto">
          {visibleNav(account.roles).map(({ path: href, label, icon: Icon }) => (
            <li key={href}>
              <Link
                href={href}
                aria-current={isCurrent(href) ? 'page' : undefined}
                className={cx(
                  'relative flex h-12 flex-col items-center justify-center gap-0.5 rounded-2xl text-[10px] font-medium transition-colors lg:h-11 lg:flex-row lg:justify-start lg:gap-3 lg:px-4 lg:text-sm',
                  isCurrent(href) ? 'text-ink' : 'text-muted hover:text-text',
                )}
              >
                {isCurrent(href) && (
                  <motion.span
                    layoutId="nav-pill"
                    transition={{ type: 'spring', stiffness: 420, damping: 36 }}
                    className="absolute inset-0 rounded-2xl bg-fresh"
                  />
                )}
                <Icon size={19} className="relative" aria-hidden />
                <span className="relative">{label}</span>
              </Link>
            </li>
          ))}
        </ul>
        <div className="space-y-1 border-t border-line pt-3">
          <Link
            href="/account"
            aria-current={path === '/account' ? 'page' : undefined}
            aria-label="My account"
            className={cx('flex items-center justify-center gap-3 rounded-2xl p-2 transition-colors hover:bg-text/5 lg:justify-start', path === '/account' && 'bg-text/5')}
          >
            <CircleUserRound size={22} className="shrink-0" aria-hidden />
            <span className="hidden min-w-0 leading-tight lg:block">
              <span className="block truncate font-medium">{account.display_name}</span>
              <span className="block truncate text-xs text-muted">{account.roles.map((r) => ROLE_LABEL[r]).join(', ')}</span>
            </span>
          </Link>
          <div className="flex flex-col gap-1 lg:flex-row">
            <button type="button" onClick={onToggleTheme} aria-label={theme === 'dark' ? 'Use light mode' : 'Use dark mode'} className="grid h-10 grow place-items-center rounded-2xl text-muted transition-colors hover:bg-text/5 hover:text-text">
              <ThemeIcon size={18} aria-hidden />
            </button>
            <button type="button" onClick={leave} aria-label="Sign out" className="grid h-10 grow place-items-center rounded-2xl text-muted transition-colors hover:bg-text/5 hover:text-text">
              <LogOut size={18} aria-hidden />
            </button>
          </div>
        </div>
      </nav>
      <div className="min-w-0 grow py-2">
        <CodesLeftNotice />
        <main key={path} className="rise">
          <Page path={path} account={account} />
        </main>
      </div>
    </div>
  );
}

/** Stays until dismissed, so nobody misses that a code is gone. */
function CodesLeftNotice() {
  const { codesLeft, dismissCodesLeft } = useSession();
  if (codesLeft === null) return null;
  return (
    <div role="status" className="glass mb-6 flex flex-wrap items-center gap-x-4 gap-y-3 rounded-3xl px-5 py-4">
      <KeyRound size={18} className="shrink-0" aria-hidden />
      <p className="grow">
        You used a recovery code. <b className="font-semibold">{codesLeft === 0 ? 'None are left' : `${codesLeft} left`}.</b>{' '}
        <Link href="/account" className="underline decoration-accent decoration-2 underline-offset-4">
          See My account
        </Link>
      </p>
      <Button tone="quiet" small onClick={dismissCodesLeft}>
        Got it
      </Button>
    </div>
  );
}

function Page({ path, account }: { path: string; account: Account }) {
  if (!canOpen(path, account.roles)) {
    const who = rolesFor(path);
    return (
      <Empty icon={CircleUserRound}>
        {who ? `This page is for ${who}. Your role does not include it.` : 'This page does not exist.'}
      </Empty>
    );
  }
  if (path.startsWith('/requests/')) return <RequestDetail id={path.split('/')[2]!} />;
  switch (path) {
    case '/':
      return <Home />;
    case '/requests':
      return <Requests />;
    case '/payouts':
      return <Payouts />;
    case '/lockers':
      return <Lockers />;
    case '/audit':
      return <Audit />;
    case '/ledger':
      return <Ledger />;
    case '/staff':
      return <Staff />;
    case '/account':
      return <MyAccount />;
    default:
      return <Empty icon={CircleUserRound}>This page does not exist.</Empty>;
  }
}
