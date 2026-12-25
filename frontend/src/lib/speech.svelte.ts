/** Read-aloud with the voices of the browser or phone. Recorded narration replaces it when available (ASSETS_NEEDED.md). */
import { i18n } from '$lib/i18n/i18n.svelte';

type Lang = 'en' | 'ur' | 'ur-Latn';
/** A browser without a fitting voice "speaks" in silence, so the screen has to say it. */
export const voice = $state({ missing: false });
// Roman Urdu is written in Latin letters: a Hindi voice reads it best, an Urdu voice expects Urdu letters.
const WANTED: Record<Lang, string[]> = {
  en: ['en-GB', 'en'],
  ur: ['ur-PK', 'ur'],
  'ur-Latn': ['hi-IN', 'hi']
};
let turn = 0;

export const canSpeak = () => typeof speechSynthesis !== 'undefined';
export function silence(): void {
  turn += 1;
  if (canSpeak()) speechSynthesis.cancel();
}
export function pick(voices: SpeechSynthesisVoice[], lang: Lang): SpeechSynthesisVoice | undefined {
  const tag = (v: SpeechSynthesisVoice) => v.lang.replace('_', '-');
  for (const want of WANTED[lang]) {
    const found = voices.find((v) => tag(v).startsWith(want));
    if (found) return found;
  }
  return undefined;
}
/** Browsers load their voices late, the first call often returns none. */
async function voices(lang: Lang): Promise<SpeechSynthesisVoice[]> {
  for (let n = 0; n < 12 && !pick(speechSynthesis.getVoices(), lang); n++)
    await new Promise((done) => setTimeout(done, 250));
  return speechSynthesis.getVoices();
}
/** Online voices stop after about 15 seconds, so long text goes sentence by sentence. */
export const parts = (text: string): string[] =>
  text
    .replace(/[\p{Extended_Pictographic}\uFE0F←→]/gu, ' ')
    .split(/(?<=[.!?۔؟])\s+|\n+/)
    .map((x) => x.trim())
    .filter((x) => /[\p{L}\p{N}]/u.test(x));

/** `lang` is the language of the text; `roman` is the same text in Roman Urdu for a browser without an Urdu voice. */
export async function speak(
  text: string,
  {
    lang = i18n.locale,
    roman,
    done
  }: { lang?: Lang; roman?: () => Promise<string | undefined>; done?: () => void } = {}
): Promise<void> {
  if (!canSpeak()) return;
  silence();
  const mine = turn;
  voice.missing = false;
  let all = speechSynthesis.getVoices();
  if (!pick(all, lang)) all = await voices(lang);
  if (mine !== turn) return;
  let chosen = pick(all, lang);
  if (!chosen && lang === 'ur' && roman) {
    const latin = pick(all, 'ur-Latn');
    const other = latin && (await roman());
    if (mine !== turn) return;
    if (other) [chosen, text] = [latin, other];
  }
  if (!chosen && lang !== 'en') {
    voice.missing = true;
    done?.();
    return;
  }
  const list = parts(text);
  if (!list.length) done?.();
  list.forEach((part, i) => {
    const u = new SpeechSynthesisUtterance(part);
    if (chosen) u.voice = chosen;
    u.lang = chosen?.lang ?? 'en-GB';
    u.rate = 0.9;
    if (i === list.length - 1) u.onend = () => mine === turn && done?.();
    speechSynthesis.speak(u);
  });
}
