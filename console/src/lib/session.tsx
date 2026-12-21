import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { api, ApiError, setCsrfToken, setSessionLostHandler } from './api';
import type { Role } from './roles';

export interface Account {
  id: string;
  display_name: string;
  roles: Role[];
}
interface SessionReply {
  account: Account;
  csrf_token: string;
  idle_minutes: number;
  /** Set only when a recovery code was used to sign in. */
  recovery_codes_left?: number | null;
}
/** The second step of signing in: one or the other. */
export type SecondFactor =
  | { totp_code: string }
  | { recovery_code: string }
  | { sms_code: string };
type State =
  | { name: 'loading' | 'offline' | 'signed-out' | 'expired' }
  | { name: 'signed-in'; account: Account; idleMinutes: number };

interface Session {
  state: State;
  requestSmsCode: (identifier: string, password: string) => Promise<void>;
  signIn: (identifier: string, password: string, second: SecondFactor) => Promise<void>;
  signOut: (everywhere?: boolean) => Promise<void>;
  dismissExpired: () => void;
  refresh: () => Promise<void>;
  /** How many recovery codes are left, right after using one. */
  codesLeft: number | null;
  dismissCodesLeft: () => void;
}

const Context = createContext<Session | null>(null);
const PING_MS = 5 * 60_000;

export function SessionProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<State>({ name: 'loading' });
  const [codesLeft, setCodesLeft] = useState<number | null>(null);

  const accept = useCallback((reply: SessionReply) => {
    setCsrfToken(reply.csrf_token);
    setState({ name: 'signed-in', account: reply.account, idleMinutes: reply.idle_minutes });
  }, []);

  const refresh = useCallback(async () => {
    try {
      accept(await api<SessionReply>('/console/auth/session'));
    } catch (error) {
      // A signed-in page that loses its session is handled below; this is the first load.
      setState((current) => {
        if (current.name === 'signed-in' || current.name === 'expired') return current;
        return { name: error instanceof ApiError && error.status === 401 ? 'signed-out' : 'offline' };
      });
    }
  }, [accept]);

  useEffect(() => {
    setSessionLostHandler(() => {
      setCsrfToken('');
      setState((current) => (current.name === 'signed-in' ? { name: 'expired' } : current));
    });
    // oxlint-disable-next-line react/set-state-in-effect -- state changes only after the reply
    void refresh();
  }, [refresh]);

  useKeepAlive(state.name === 'signed-in' ? state.idleMinutes : null, refresh);

  const value = useMemo<Session>(
    () => ({
      state,
      refresh,
      codesLeft,
      dismissCodesLeft: () => setCodesLeft(null),
      requestSmsCode: async (identifier, password) => {
        await api('/console/auth/sms-code', {
          method: 'POST',
          body: { identifier, password },
          anonymous: true,
        });
      },
      signIn: async (identifier, password, second) => {
        const reply = await api<SessionReply>('/console/auth/login', {
          method: 'POST',
          body: { identifier, password, ...second },
          anonymous: true,
        });
        setCodesLeft(reply.recovery_codes_left ?? null);
        accept(reply);
      },
      signOut: async (everywhere = false) => {
        if (everywhere) {
          await api('/console/me/sessions/sign-out', { method: 'POST', body: { include_current: true } });
        } else {
          await api('/console/auth/logout', { method: 'POST' });
        }
        setCsrfToken('');
        setState({ name: 'signed-out' });
      },
      dismissExpired: () => setState({ name: 'signed-out' }),
    }),
    [state, codesLeft, refresh, accept],
  );
  return <Context value={value}>{children}</Context>;
}

/**
 * The server ends a session after 30 quiet minutes. Reading or typing makes no
 * requests, so tell it every few minutes while the person is active, and look
 * once they have been away long enough for the session to have ended.
 */
function useKeepAlive(idleMinutes: number | null, refresh: () => Promise<void>) {
  const lastActive = useRef(0);
  const lastPing = useRef(0);
  useEffect(() => {
    if (idleMinutes === null) return;
    lastActive.current = lastPing.current = Date.now();
    const mark = () => {
      lastActive.current = Date.now();
    };
    const events = ['pointerdown', 'keydown', 'wheel'] as const;
    for (const name of events) window.addEventListener(name, mark, { passive: true });
    const timer = setInterval(() => {
      const now = Date.now();
      const activeSincePing = lastActive.current > lastPing.current && now - lastPing.current > PING_MS;
      const away = now - Math.max(lastActive.current, lastPing.current) > (idleMinutes + 1) * 60_000;
      if (activeSincePing || away) {
        lastPing.current = now;
        void refresh();
      }
    }, 30_000);
    return () => {
      clearInterval(timer);
      for (const name of events) window.removeEventListener(name, mark);
    };
  }, [idleMinutes, refresh]);
}

export function useSession(): Session {
  const session = useContext(Context);
  if (!session) throw new Error('useSession needs a SessionProvider');
  return session;
}

/** The signed-in person. Only call this below the signed-in shell. */
export function useAccount(): Account {
  const { state } = useSession();
  if (state.name !== 'signed-in') throw new Error('Not signed in');
  return state.account;
}
