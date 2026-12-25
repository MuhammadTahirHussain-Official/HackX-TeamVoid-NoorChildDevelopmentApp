/**
 * ICU MessageFormat i18n for `ur` (Urdu script, RTL), `ur-Latn` (Roman Urdu, LTR) and `en` (LTR).
 * Catalogues are lazy-loaded so only the active language ships in the initial bundle.
 */
import { IntlMessageFormat } from 'intl-messageformat';

export const LOCALES = ['ur', 'ur-Latn', 'en'] as const;
export type Locale = (typeof LOCALES)[number];
export type Catalogue = Record<string, string>;
export const STORAGE_KEY = 'nour.locale';

const loaders: Record<Locale, () => Promise<{ default: Catalogue }>> = {
  ur: () => import('./messages/ur.json'),
  'ur-Latn': () => import('./messages/ur-Latn.json'),
  en: () => import('./messages/en.json')
};

export function isLocale(v: unknown): v is Locale {
  return typeof v === 'string' && (LOCALES as readonly string[]).includes(v);
}

export function dirFor(locale: Locale): 'rtl' | 'ltr' {
  return locale === 'ur' ? 'rtl' : 'ltr';
}

/** Intl locale used for plural/number rules. Roman Urdu follows Urdu grammar. */
export function intlLocale(locale: Locale): string {
  return locale === 'en' ? 'en' : 'ur';
}

class I18nState {
  locale = $state<Locale>('en');
  chosen = $state(false);
  catalogues = $state<Partial<Record<Locale, Catalogue>>>({});
}

export const i18n = new I18nState();
// eslint-disable-next-line svelte/prefer-svelte-reactivity -- formatter cache is intentionally non-reactive
const cache = new Map<string, IntlMessageFormat>();

export async function loadLocale(locale: Locale): Promise<Catalogue> {
  const existing = i18n.catalogues[locale];
  if (existing) return existing;
  const mod = await loaders[locale]();
  i18n.catalogues = { ...i18n.catalogues, [locale]: mod.default };
  return mod.default;
}

export function storedLocale(): Locale | null {
  try {
    const v = globalThis.localStorage?.getItem(STORAGE_KEY);
    return isLocale(v) ? v : null;
  } catch {
    return null;
  }
}

export function applyToDocument(locale: Locale): void {
  if (typeof document === 'undefined') return;
  document.documentElement.lang = locale;
  document.documentElement.dir = dirFor(locale);
}

export async function setLocale(locale: Locale, persist = true): Promise<void> {
  await loadLocale(locale);
  i18n.locale = locale;
  if (persist) {
    i18n.chosen = true;
    try {
      globalThis.localStorage?.setItem(STORAGE_KEY, locale);
    } catch {
      /* storage may be unavailable (private mode) */
    }
  }
  applyToDocument(locale);
}

/** Initialise from storage; returns whether the user has chosen a language before. */
export async function initLocale(fallback: Locale = 'en'): Promise<boolean> {
  const saved = storedLocale();
  await setLocale(saved ?? fallback, false);
  i18n.chosen = saved !== null;
  if (!loaded('en')) void loadLocale('en');
  return i18n.chosen;
}

function loaded(locale: Locale): boolean {
  return i18n.catalogues[locale] !== undefined;
}

export type Values = Record<string, string | number | boolean | Date | null | undefined>;

/** Translate `key` in the current locale; falls back to English, then to the key itself. */
export function t(key: string, values?: Values): string {
  const locale = i18n.locale;
  const cat = i18n.catalogues[locale];
  let msg = cat?.[key];
  let used: Locale = locale;
  if (msg === undefined) {
    msg = i18n.catalogues.en?.[key];
    used = 'en';
  }
  if (msg === undefined) return key;
  const ck = `${used}\u0000${key}`;
  let fmt = cache.get(ck);
  if (!fmt) {
    fmt = new IntlMessageFormat(msg, intlLocale(used), undefined, { ignoreTag: true });
    cache.set(ck, fmt);
  }
  const out = fmt.format(values as Record<string, string | number>);
  return Array.isArray(out) ? out.join('') : String(out);
}

export const LANGUAGE_NAMES: Record<Locale, string> = { ur: 'اردو', 'ur-Latn': 'Roman Urdu', en: 'English' };
