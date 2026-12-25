/** Current household membership (one household per account, §3.4). */
import { api, type Schemas } from '$lib/api/client';

export type Household = Schemas['HouseholdOut'];
export type Member = Schemas['MemberOut'];
export type ConsentState = Schemas['ConsentStateOut'];

export const PENDING_INVITE_KEY = 'nour.pending_invite';

class HouseholdState {
  current = $state<Household | null>(null);
  loaded = $state(false);
  accessEnded = $state(false);

  get isGuardian(): boolean {
    return this.current?.my_role === 'primary_guardian' || this.current?.my_role === 'co_guardian';
  }

  reset(): void {
    this.current = null;
    this.loaded = false;
    this.accessEnded = false;
  }
}

export const household = new HouseholdState();

/** Load (or reload) the caller's household. Returns null when the caller has none. */
export async function loadHousehold(): Promise<Household | null> {
  const { data } = await api.GET('/api/v1/me/households');
  household.accessEnded = data?.access_ended ?? false;
  const first = data?.items[0];
  if (!first) {
    household.current = null;
    household.loaded = true;
    return null;
  }
  const res = await api.GET('/api/v1/households/{hid}', { params: { path: { hid: first.household_id } } });
  household.current = res.data ?? null;
  household.loaded = true;
  return household.current;
}

export function pendingInvite(): string | null {
  try {
    return localStorage.getItem(PENDING_INVITE_KEY);
  } catch {
    return null;
  }
}

export function setPendingInvite(code: string | null): void {
  try {
    if (code) localStorage.setItem(PENDING_INVITE_KEY, code);
    else localStorage.removeItem(PENDING_INVITE_KEY);
  } catch {
    /* storage unavailable: the code stays in the URL */
  }
}

/** Text for the device share sheet / WhatsApp intent (no WhatsApp API, FR-HH-02). */
export function inviteShareText(intro: string, code: string, origin: string): string {
  return `${intro}\n${origin}/join?code=${code}\n${code}`;
}

export function whatsappHref(text: string): string {
  return `https://wa.me/?text=${encodeURIComponent(text)}`;
}
