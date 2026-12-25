/**
 * What the app keeps on this phone (§11.7): Today's pack, the activity library and feedback waiting to be sent.
 * Everything is wiped on logout (SECURITY_RULES §5). If storage is not available the app simply works online only.
 */
import { openDB, type IDBPDatabase } from 'idb';

let opened: Promise<IDBPDatabase> | null = null;
const db = () =>
  (opened ??= openDB('nour', 1, {
    upgrade(d) {
      d.createObjectStore('kv');
      d.createObjectStore('outbox');
    }
  }));

async function quiet<T>(fallback: T, act: (d: IDBPDatabase) => Promise<T>): Promise<T> {
  try {
    return await act(await db());
  } catch {
    opened = null;
    return fallback;
  }
}

const put = (key: string, value: unknown) =>
  quiet(undefined, async (d) => void (await d.put('kv', JSON.parse(JSON.stringify(value)), key)));
const get = <T>(key: string) => quiet<T | null>(null, async (d) => ((await d.get('kv', key)) as T) ?? null);

export const savePack = (pack: unknown) => put('today', pack);
export const loadPack = <T>() => get<T>('today');
export const saveLibrary = (locale: string, data: unknown) => put(`library.${locale}`, data);
export const loadLibrary = <T>(locale: string) => get<T>(`library.${locale}`);

/** Who is signed in on this phone, so that Today also opens without a connection. Removed with everything else. */
export const saveMe = (me: unknown) => put('me', me);
export const loadMe = <T>() => get<T>('me');
export const forgetMe = () => quiet(undefined, (d) => d.delete('kv', 'me'));

interface Waiting<T> {
  child: string;
  event: T;
}
export const queue = (child: string, event: { client_event_id: string }) =>
  quiet(undefined, async (d) => {
    await d.put('outbox', JSON.parse(JSON.stringify({ child, event })), event.client_event_id);
  });
export const waiting = () => quiet(0, (d) => d.count('outbox'));
export const outbox = <T>() =>
  quiet<[string, T[]][]>([], async (d) => {
    const by = new Map<string, T[]>();
    for (const w of (await d.getAll('outbox')) as Waiting<T>[])
      by.set(w.child, [...(by.get(w.child) ?? []), w.event]);
    return [...by];
  });
export const unqueue = (ids: string[]) =>
  quiet(undefined, async (d) => {
    for (const id of ids) await d.delete('outbox', id);
  });
export const wipe = () =>
  quiet(undefined, async (d) => {
    await d.clear('kv');
    await d.clear('outbox');
  });
