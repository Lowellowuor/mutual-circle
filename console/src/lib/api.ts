/** One small client for the staff API: cookie session, CSRF token, clear errors. */

export const API_BASE = (
  (import.meta.env.VITE_API_BASE_URL as string | undefined) || 'http://localhost:8000'
).replace(/\/$/, '');

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

// Kept in memory only. After a reload the session endpoint hands it out again.
let csrfToken = '';
let onSessionLost: () => void = () => {};

export const setCsrfToken = (token: string) => {
  csrfToken = token;
};
export const setSessionLostHandler = (handler: () => void) => {
  onSessionLost = handler;
};

interface Options {
  method?: 'GET' | 'POST' | 'PATCH' | 'DELETE';
  body?: unknown;
  /** Sign-in and invite calls: a 401 there means "wrong details", not "session over". */
  anonymous?: boolean;
}

async function send(path: string, { method = 'GET', body, anonymous }: Options): Promise<Response> {
  const headers: Record<string, string> = {};
  if (body !== undefined) headers['Content-Type'] = 'application/json';
  if (method !== 'GET' && csrfToken) headers['X-CSRF-Token'] = csrfToken;

  let response: Response;
  try {
    response = await fetch(API_BASE + path, {
      method,
      headers,
      credentials: 'include',
      cache: 'no-store',
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, 'Cannot reach the server. Check your connection and try again.');
  }
  if (response.ok) return response;

  if (response.status === 401 && !anonymous) onSessionLost();
  const reason = await response
    .json()
    .then((data: { reason?: unknown }) => data.reason)
    .catch(() => null);
  throw new ApiError(
    response.status,
    typeof reason === 'string' && response.status < 500
      ? reason
      : 'Something went wrong on the server. Please try again.',
  );
}

export async function api<T>(path: string, options: Options = {}): Promise<T> {
  return (await send(path, options)).json() as Promise<T>;
}

export async function apiBlob(path: string): Promise<Blob> {
  return (await send(path, {})).blob();
}

export async function download(path: string, filename: string): Promise<void> {
  saveFile(await apiBlob(path), filename);
}

export function saveFile(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = filename;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}

export const messageOf = (error: unknown): string =>
  error instanceof Error ? error.message : 'Something went wrong. Please try again.';
