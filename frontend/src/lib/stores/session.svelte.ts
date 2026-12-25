import {
  api,
  csrfHeader,
  onSessionChange,
  refreshSession,
  serverUnreachable,
  setAccessToken,
  type Me,
  type SessionOut
} from '$lib/api/client';
import { isLocale, setLocale } from '$lib/i18n/i18n.svelte';
import { care } from '$lib/care.svelte';
import { forgetMe, loadMe, saveMe, wipe } from '$lib/offline/store';
import { household, type Household } from '$lib/stores/household.svelte';

class SessionState {
  user = $state<Me | null>(null);
  ready = $state(false);

  apply(s: SessionOut | null): void {
    if (s) {
      setAccessToken(s.access_token);
      this.user = s.user;
    } else {
      setAccessToken(null);
      this.user = null;
    }
  }
}

export const session = new SessionState();
onSessionChange((s) => {
  session.apply(s);
  if (!s) void forgetMe(); // signed out or access taken away: no offline opening either
});

interface SavedMe {
  user: Me;
  household: Household;
}
/** Called when the household is loaded: the next start may be without a connection. */
export async function rememberMe(): Promise<void> {
  if (session.user && household.current) await saveMe({ user: session.user, household: household.current });
}

/** Restore a session from the refresh cookie (called by the app layout). */
export async function restoreSession(): Promise<boolean> {
  if (session.user) {
    session.ready = true;
    return true;
  }
  let ok = await refreshSession();
  if (!ok && serverUnreachable()) {
    const me = await loadMe<SavedMe>();
    if (me) {
      session.user = me.user;
      household.current = me.household;
      household.loaded = true;
      ok = true;
    }
  }
  session.ready = true;
  return ok;
}

export async function signedIn(s: SessionOut): Promise<void> {
  const before = await loadMe<SavedMe>();
  if (before && before.user.id !== s.user.id) await wipe(); // another adult on the same phone
  session.apply(s);
  if (isLocale(s.user.preferred_locale)) await setLocale(s.user.preferred_locale);
}

export async function logout(allDevices = false): Promise<void> {
  await fetch('/api/v1/auth/logout', {
    method: 'POST',
    credentials: 'same-origin',
    headers: { 'Content-Type': 'application/json', ...csrfHeader() },
    body: JSON.stringify({ all_devices: allDevices })
  }).catch(() => undefined);
  session.apply(null);
  household.reset();
  // Per-user caches (offline pack, outbox) are wiped on logout (SECURITY_RULES §5).
  care.child = care.today = null;
  await wipe();
  try {
    sessionStorage.clear();
  } catch {
    /* ignore */
  }
}

export async function reloadMe(): Promise<void> {
  const { data } = await api.GET('/api/v1/me');
  if (data) session.user = data;
}
