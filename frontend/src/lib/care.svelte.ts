/** Plan, Today, check-in and progress data. These endpoints return plain JSON, typed here. */
import { api, asProblem, type Schemas } from '$lib/api/client';
import { problemMessage } from '$lib/errors';
import { i18n, t, type Locale } from '$lib/i18n/i18n.svelte';
import { household } from '$lib/stores/household.svelte';
import { weekdayOf } from '$lib/dates';
export { isoToday } from '$lib/dates';
import * as store from '$lib/offline/store';

export interface CareCard {
  key: string;
  title: string;
  body: string;
  steps: string[];
  contacts: { name: string; phone?: string; city?: string; type?: string }[];
  sample: boolean;
  event_id?: string;
  tier?: 'URGENT' | 'PROMPT' | 'ROUTINE';
  status?: string;
  topic?: string | null;
}
export interface Slot {
  id: string;
  date: string;
  start: string;
  minutes: number;
  kind: string;
  members: string[];
  mine: boolean;
  full: boolean;
  status: string;
  version: number;
  domain?: string;
  title?: string;
  text?: string;
  success?: string;
  anchor?: string;
  activity_id?: string;
  level?: number;
  skip_reason?: string | null;
  reasons?: { code: string; domain?: string; interest?: string }[];
  alternatives?: { id: string; title: string }[];
}
export interface Activity {
  id: string;
  title: string;
  success: string;
  steps: string[];
  level: number;
  domain: string;
  also: string[];
  age: [number, number];
  minutes: [number, number];
  setting: string[];
  materials: string[];
  no_materials: boolean;
  interests: string[];
  calm: number;
  participants: number | null;
  youtube: string | null;
  sample: boolean;
  easier: string | null;
  harder: string | null;
}
export interface Branch {
  code: string;
  label: string;
  tips: string[];
}
export interface Library {
  version: string;
  items: Activity[];
  not_responding: Branch[];
}
export interface Plan {
  id: string;
  status: string;
  week_start: string;
  starts_on: string;
  programme_week: number;
  mode: string;
  time_short: boolean;
  paused: boolean;
  resume_on: string | null;
  carried_forward: boolean;
  version: number;
  minutes_by_member: Record<string, { solo?: number; joint?: number }>;
  slots: Slot[];
  suggestions: {
    id: string;
    member_id: string;
    code: string;
    dow_mask: number;
    start: string;
    end: string;
    gain_sessions: number;
  }[];
}
export interface Run {
  id: string;
  status: 'queued' | 'running' | 'succeeded' | 'failed';
  error_code: string | null;
  missing: string[];
  poll_after_ms: number;
}
export interface Proposal {
  id: string;
  rule_code: string;
  payload: Record<string, unknown>;
  title: string | null;
  private: boolean;
}
/** The question after four weeks (guardians only). `target` is the new number of activities a day. */
export interface Month {
  id: string;
  done: number;
  target: number;
  target_before: number;
}
export interface Plans {
  week_start: string;
  active: Plan | null;
  proposed: Plan | null;
  run: Run | null;
  proposals: Proposal[];
  month?: Month | null;
}
export interface TodayPack {
  child: { id: string; nickname: string; avatar: string };
  member_id: string;
  has_plan: boolean;
  month?: Month | null;
  paused: { plan_id: string; reason: string | null } | null;
  cards: CareCard[];
  days: { date: string; slots: Slot[]; family_done: number; family_planned: number }[];
  activities: Record<string, Activity>;
  screen: { target: number; last: number | null; baseline: number } | null;
}
export interface SessionEvent {
  client_event_id: string;
  slot_id: string | null;
  activity_id: string;
  date: string;
  occurred_at: string;
  response: 'engaged' | 'partly_engaged' | 'not_engaged' | 'did_not_happen';
  minutes?: number;
  led_by?: string;
  ease?: number;
  success?: boolean;
  tags?: string[];
  context?: string[];
  skip_reason?: string | null;
  note?: string;
}

type Method = 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE';
type Raw = Record<
  Method,
  (url: string, init?: object) => Promise<{ data?: unknown; error?: unknown; response: Response }>
>;
export interface Result<T> {
  data: T | null;
  error: string | null;
  status: number;
  problem?: Record<string, unknown>;
}

/** One JSON call through the shared client (token refresh included). Never throws. */
export async function rest<T>(
  method: Method,
  path: string,
  body?: unknown,
  headers?: Record<string, string>
): Promise<Result<T>> {
  try {
    const init = { ...(body === undefined ? {} : { body }), ...(headers ? { headers } : {}) };
    const r = await (api as unknown as Raw)[method](`/api/v1${path}`, init);
    if (r.response.ok) return { data: (r.data ?? null) as T | null, error: null, status: r.response.status };
    const p = asProblem(r.error, r.response.status);
    return {
      data: null,
      error: problemMessage(p),
      status: r.response.status,
      problem: p as unknown as Record<string, unknown>
    };
  } catch {
    return { data: null, error: t('care.offline'), status: 0 };
  }
}

class CareState {
  members = $state<Schemas['MemberOut'][]>([]);
  child = $state<Schemas['ChildOut'] | null>(null);
  today = $state<TodayPack | null>(null);
  stale = $state(false);
  waiting = $state(0);
}
export const care = new CareState();

/** The household's child (one child per household in the MVP). */
export async function loadChild(): Promise<Schemas['ChildOut'] | null> {
  const hid = household.current?.id;
  if (!hid) return null;
  if (care.child?.household_id === hid) return care.child;
  const [r, m] = await Promise.all([
    rest<Schemas['ChildOut'][]>('GET', `/households/${hid}/children`),
    rest<Schemas['MemberOut'][]>('GET', `/households/${hid}/members`)
  ]);
  care.members = m.data ?? care.members;
  care.child = r.data?.[0] ?? null;
  return care.child;
}

/** Today from the network, or the saved copy when offline. Waiting feedback is sent first. */
export async function loadToday(): Promise<string | null> {
  await syncOutbox();
  const child = await loadChild();
  if (child) {
    const r = await rest<TodayPack>('GET', `/me/today?child_id=${child.id}`);
    if (r.data) {
      care.today = r.data;
      care.stale = false;
      await store.savePack(r.data);
      return null;
    }
    if (r.status !== 0) return r.error;
  }
  const saved = await store.loadPack<TodayPack>();
  care.today = saved;
  care.stale = saved !== null;
  return null;
}

/** Save feedback at once; without a connection it waits on this phone. */
export async function sendSession(
  e: SessionEvent
): Promise<{ cards: CareCard[]; queued: boolean; error: string | null }> {
  const child = care.today?.child.id ?? care.child?.id;
  if (!child) return { cards: [], queued: false, error: t('error.generic') };
  const r = await rest<{ cards: CareCard[] }>('POST', `/children/${child}/sessions`, e);
  if (r.status === 0) {
    await store.queue(child, e);
    care.waiting = await store.waiting();
    return { cards: [], queued: true, error: null };
  }
  return { cards: r.data?.cards ?? [], queued: false, error: r.error };
}

export async function syncOutbox(): Promise<void> {
  for (const [child, items] of await store.outbox<SessionEvent>()) {
    const r = await rest<{ client_event_id: string }[]>('POST', `/children/${child}/sync`, {
      items: items.slice(0, 200)
    });
    if (r.data) await store.unqueue(r.data.map((x) => x.client_event_id));
  }
  care.waiting = await store.waiting();
}

/** Ask for a plan and wait until it is ready. */
export async function makePlan(childId: string, light?: boolean, wait = sleep): Promise<Result<Run>> {
  const r = await rest<Run>(
    'POST',
    `/children/${childId}/plan-generations`,
    light === undefined ? {} : { light }
  );
  return r.data ? waitForRun(r.data, wait) : r;
}
export async function waitForRun(run: Run, wait = sleep): Promise<Result<Run>> {
  let r: Result<Run> = { data: run, error: null, status: 202 };
  for (let n = 0; n < 60 && r.data && (r.data.status === 'queued' || r.data.status === 'running'); n++) {
    await wait(r.data.poll_after_ms);
    r = await rest<Run>('GET', `/plan-generations/${r.data.id}`);
  }
  return r;
}
const sleep = (ms: number) => new Promise<void>((done) => setTimeout(done, ms));

export const library = (() => {
  let kept: { locale: Locale; data: Library } | null = null;
  return async (): Promise<Library | null> => {
    if (kept?.locale === i18n.locale) return kept.data;
    const r = await rest<Library>('GET', `/content/activities?locale=${i18n.locale}`);
    if (r.data) {
      kept = { locale: i18n.locale, data: r.data };
      await store.saveLibrary(i18n.locale, r.data);
      return r.data;
    }
    return store.loadLibrary<Library>(i18n.locale);
  };
})();

/** The steps in Roman Urdu, for reading aloud where the browser has no Urdu voice. */
export async function romanSteps(id: string): Promise<string[]> {
  const r = await rest<Library>('GET', '/content/activities?locale=ur-Latn');
  return (r.data?.items.find((a) => a.id === id)?.steps ?? []).map((x) => named(x));
}

/** Content uses {CHILD}; the nickname is filled in only on this device. */
export const named = (text: string | undefined, name?: string) =>
  (text ?? '').replaceAll(
    '{CHILD}',
    name ?? care.child?.nickname ?? care.today?.child.nickname ?? t('care.child')
  );

export const memberName = (id: string) =>
  care.members.find((m) => m.id === id)?.display_name ?? t('care.someone');

export const dayLabel = (iso: string) => `${t(`day.${weekdayOf(iso)}`)} ${Number(iso.slice(8))}`;

interface ConsentState {
  consent_type: string;
  current_version: number;
  granted: boolean | null;
}
const consentsOf = () =>
  rest<ConsentState[]>('GET', `/households/${household.current?.id}/consents`).then((r) => ({
    error: r.error,
    ai: r.data?.find((c) => c.consent_type === 'ai_assistant')
  }));
/** Whether this adult lets the AI helper read what they write. Unknown (offline) counts as yes: the server decides. */
export async function aiAllowed(): Promise<boolean> {
  const { ai } = await consentsOf();
  return !ai || ai.granted === true; // null: never asked
}
/** This adult's own choice, made with one tap. Returns a message when it was not saved. */
export async function allowAi(): Promise<string | null> {
  const { ai, error } = await consentsOf();
  if (error) return error;
  const item = {
    consent_type: 'ai_assistant',
    granted: true,
    document_version: ai?.current_version,
    shown_locale: i18n.locale,
    method: 'tap'
  };
  return (await rest('POST', `/households/${household.current?.id}/consents`, { items: [item] })).error;
}

/** The fixed sentence for a notification; an early reminder also says when the activity starts. */
export const noteText = (n: { type: string; time?: string | null }) =>
  n.time ? t(`notify.${n.type}_at`, { time: n.time }) : t(`notify.${n.type}`);

/** Open a printable page (D-39) in a new tab. The page is fetched with the caller's own sign-in. */
export async function openPrintable(path: string): Promise<string | null> {
  const win = window.open('', '_blank');
  const res = await (api as unknown as Raw).GET(`/api/v1${path}`, { parseAs: 'text' }).catch(() => null);
  if (!res?.response.ok || typeof res.data !== 'string' || !win) {
    win?.close();
    return t('error.generic');
  }
  win.document.write(res.data);
  win.document.close();
  return null;
}
