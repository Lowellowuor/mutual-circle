import { vi } from 'vitest';
import { API_BASE } from '../lib/api';
import type { Role } from '../lib/roles';

export interface Call {
  method: string;
  path: string;
  body: unknown;
  headers: Record<string, string>;
  credentials: RequestCredentials | undefined;
}
type Reply = { status?: number; body?: unknown; file?: { bytes: Uint8Array<ArrayBuffer>; type: string } };
type Route = Reply | ((call: Call) => Reply);

/** A pretend API. Keys look like "POST /console/auth/login"; anything else is a 404. */
export function fakeServer(routes: Record<string, Route>) {
  const calls: Call[] = [];
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string, init: RequestInit = {}) => {
      const call: Call = {
        method: init.method ?? 'GET',
        path: url.replace(API_BASE, ''),
        body: init.body ? JSON.parse(init.body as string) : undefined,
        headers: init.headers as Record<string, string>,
        credentials: init.credentials,
      };
      calls.push(call);
      const route = routes[`${call.method} ${call.path.split('?')[0]}`];
      const { status = 200, body = {}, file } = typeof route === 'function' ? route(call) : (route ?? { status: 404, body: { reason: 'Not found' } });
      if (file) return new Response(file.bytes, { status, headers: { 'Content-Type': file.type } });
      return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
    }),
  );
  return { calls, routes };
}

export const refused = (status: number, reason: string): Reply => ({ status, body: { ok: false, reason, status } });

export const signedIn = (...roles: Role[]): Reply => ({
  body: {
    account: { id: 'a-1', display_name: 'Wanjiru Kamau', roles },
    csrf_token: 'csrf-1',
    expires_at: '2030-01-01T00:00:00Z',
    idle_minutes: 30,
  },
});
