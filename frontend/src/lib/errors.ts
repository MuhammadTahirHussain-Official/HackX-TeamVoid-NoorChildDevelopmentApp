import type { Problem } from '$lib/api/client';
import { t } from '$lib/i18n/i18n.svelte';

/** Map an RFC 9457 problem to a localised message. Unknown codes fall back to a generic message. */
export function problemMessage(p: Problem | null | undefined): string {
  if (!p) return t('error.generic');
  const code = p.code ?? p.type?.split('/').pop() ?? '';
  const candidates = [p.message_key, `auth.error.${code}`, `household.error.${code}`, `error.${code}`].filter(
    Boolean
  ) as string[];
  for (const key of candidates) {
    const msg = t(key);
    if (msg !== key) return msg;
  }
  if (p.status === 429) return t('error.rate_limited');
  return t('error.generic');
}
