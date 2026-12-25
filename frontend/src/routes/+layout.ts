import { initLocale } from '$lib/i18n/i18n.svelte';

export const ssr = false;
export const prerender = false;
export const trailingSlash = 'never';

export async function load(): Promise<Record<string, never>> {
  const nav = typeof navigator !== 'undefined' ? navigator.language : 'en';
  await initLocale(nav.toLowerCase().startsWith('ur') ? 'ur' : 'en');
  return {};
}
