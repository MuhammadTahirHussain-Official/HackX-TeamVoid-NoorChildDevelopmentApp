/**
 * Typed API client (openapi-fetch over the generated schema). The access token lives in memory only;
 * on a 401 the client refreshes once via the HttpOnly cookie (+ CSRF double-submit header) and retries.
 */
import createClient, { type Middleware } from 'openapi-fetch';
import type { components, paths } from './schema';

export type Schemas = components['schemas'];
export type Me = Schemas['MeOut'];
export type SessionOut = Schemas['SessionOut'];

export interface Problem {
  type: string;
  title: string;
  status: number;
  code?: string;
  request_id?: string;
  detail?: string;
  message_key?: string;
  retry_after?: number;
  errors?: { loc: string[]; msg: string; message_key?: string }[];
}

let accessToken: string | null = null;
let refreshing: Promise<boolean> | null = null;
let unreachable = false;
let onSession: ((s: SessionOut | null) => void) | null = null;

export function setAccessToken(token: string | null): void {
  accessToken = token;
}

export function getAccessToken(): string | null {
  return accessToken;
}

export function onSessionChange(cb: (s: SessionOut | null) => void): void {
  onSession = cb;
}

export function readCookie(name: string): string | null {
  if (typeof document === 'undefined') return null;
  const m = document.cookie.split('; ').find((c) => c.startsWith(`${name}=`));
  return m ? decodeURIComponent(m.slice(name.length + 1)) : null;
}

export function csrfHeader(): Record<string, string> {
  const token = readCookie('nour_csrf');
  return token ? { 'X-CSRF-Token': token } : {};
}

/** True when the last refresh got no answer at all, which is not the same as being signed out. */
export const serverUnreachable = () => unreachable;

/** Try to obtain a fresh access token from the refresh cookie. Concurrent callers share one request. */
export function refreshSession(fetchImpl: typeof fetch = fetch): Promise<boolean> {
  refreshing ??= (async () => {
    try {
      const res = await fetchImpl('/api/v1/auth/refresh', {
        method: 'POST',
        credentials: 'same-origin',
        headers: csrfHeader()
      });
      unreachable = res.status >= 500;
      if (unreachable) return false;
      if (!res.ok) {
        setAccessToken(null);
        onSession?.(null);
        return false;
      }
      const body = (await res.json()) as SessionOut;
      setAccessToken(body.access_token);
      onSession?.(body);
      return true;
    } catch {
      unreachable = true;
      return false;
    } finally {
      refreshing = null;
    }
  })();
  return refreshing;
}

const authMiddleware: Middleware = {
  onRequest({ request }) {
    if (accessToken && !request.headers.has('Authorization')) {
      request.headers.set('Authorization', `Bearer ${accessToken}`);
    }
    const lang = document.documentElement.lang;
    if (lang) request.headers.set('Accept-Language', lang);
    return request;
  },
  async onResponse({ request, response }) {
    const url = new URL(request.url, 'http://x');
    if (response.status !== 401 || url.pathname.startsWith('/api/v1/auth/')) return response;
    if (!(await refreshSession())) return response;
    const retry = new Request(request, { headers: new Headers(request.headers) });
    retry.headers.set('Authorization', `Bearer ${accessToken}`);
    return fetch(retry);
  }
};

export const api = createClient<paths>({ baseUrl: '', credentials: 'same-origin' });
api.use(authMiddleware);

/** Normalise an openapi-fetch error into a Problem. */
export function asProblem(error: unknown, status = 0): Problem {
  if (error && typeof error === 'object' && 'title' in error) return error as Problem;
  return { type: 'about:blank', title: 'Network error', status };
}
