import { SessionProvider, useSession } from './lib/session';
import { usePath } from './lib/router';
import { useTheme } from './lib/theme';
import { AcceptInvite } from './screens/AcceptInvite';
import { Expired, Offline, SignIn } from './screens/SignIn';
import { Shell } from './screens/Shell';
import { Logo } from './ui/kit';
import { ToastProvider } from './ui/Toast';

export function App() {
  const { theme, toggle } = useTheme();
  return (
    <SessionProvider>
      <ToastProvider>
        <div className="blobs" aria-hidden>
          <i />
          <i />
          <i />
        </div>
        <Screen theme={theme} onToggleTheme={toggle} />
      </ToastProvider>
    </SessionProvider>
  );
}

function Screen({ theme, onToggleTheme }: { theme: 'light' | 'dark'; onToggleTheme: () => void }) {
  const path = usePath();
  const { state } = useSession();
  if (path === '/accept-invite') return <AcceptInvite />;
  switch (state.name) {
    case 'loading':
      return (
        <div role="status" aria-label="Loading" className="grid min-h-dvh animate-pulse place-items-center">
          <Logo size={72} />
        </div>
      );
    case 'offline':
      return <Offline />;
    case 'expired':
      return <Expired />;
    case 'signed-out':
      return <SignIn />;
    case 'signed-in':
      return <Shell account={state.account} path={path} theme={theme} onToggleTheme={onToggleTheme} />;
  }
}
