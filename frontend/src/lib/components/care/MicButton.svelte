<script lang="ts">
  /**
   * Speak instead of typing. The recording is sent once, never saved, and the text is edited before it is sent.
   * Without a speech service the browser's own recogniser can be used, after a clear notice.
   */
  import { onDestroy } from 'svelte';
  import { getAccessToken } from '$lib/api/client';
  import { i18n, t } from '$lib/i18n/i18n.svelte';
  import Icon from '$components/Icon.svelte';
  import Button from '$components/Button.svelte';
  let { childId, ontext }: { childId: string; ontext: (text: string) => void } = $props();

  interface Recogniser {
    lang: string;
    onresult: (e: { results: { transcript: string }[][] }) => void;
    onerror: () => void;
    onend: () => void;
    start(): void;
    stop(): void;
  }
  type Maker = new () => Recogniser;
  const LIMIT_MS = 55_000;
  let phase = $state<'idle' | 'recording' | 'working'>('idle');
  let msg = $state('');
  let ask = $state(false);
  let recorder: MediaRecorder | null = null;
  let recogniser: Recogniser | null = null;
  let timer = 0;
  let cancelled = false;

  const browserMaker = (): Maker | undefined => {
    const w = window as unknown as { SpeechRecognition?: Maker; webkitSpeechRecognition?: Maker };
    return w.SpeechRecognition ?? w.webkitSpeechRecognition;
  };

  async function toggle() {
    msg = '';
    if (phase === 'recording') {
      recorder?.stop();
      recogniser?.stop();
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const parts: Blob[] = [];
      recorder = new MediaRecorder(stream, { audioBitsPerSecond: 24_000 });
      recorder.ondataavailable = (e) => parts.push(e.data);
      recorder.onstop = () => {
        clearTimeout(timer);
        stream.getTracks().forEach((track) => track.stop());
        if (!cancelled) void upload(new Blob(parts, { type: recorder?.mimeType }));
      };
      recorder.start();
      phase = 'recording';
      timer = window.setTimeout(() => recorder?.stop(), LIMIT_MS);
    } catch {
      msg = t('mic.blocked');
    }
  }
  async function upload(audio: Blob) {
    phase = 'working';
    try {
      const r = await fetch(`/api/v1/stt/transcribe?child_id=${childId}`, {
        method: 'POST',
        headers: {
          Authorization: `Bearer ${getAccessToken() ?? ''}`,
          'Content-Type': audio.type || 'audio/webm'
        },
        body: audio
      });
      if (r.ok) ontext(((await r.json()) as { text: string }).text);
      else if (r.status === 503 && browserMaker()) ask = true;
      else msg = t(r.status === 403 ? 'mic.consent' : r.status === 422 ? 'mic.nothing' : 'mic.unavailable');
    } catch {
      msg = t('care.offline');
    }
    phase = 'idle';
  }
  function useBrowser() {
    ask = false;
    const Maker = browserMaker();
    if (!Maker) return;
    recogniser = new Maker();
    recogniser.lang = i18n.locale === 'en' ? 'en-US' : 'ur-PK';
    recogniser.onresult = (e) => ontext(e.results[0]?.[0]?.transcript ?? '');
    recogniser.onerror = () => (msg = t('mic.nothing'));
    recogniser.onend = () => {
      phase = 'idle';
      recogniser = null;
    };
    recorder = null;
    phase = 'recording';
    recogniser.start();
  }
  onDestroy(() => {
    cancelled = true;
    clearTimeout(timer);
    if (recorder?.state === 'recording') recorder.stop();
    recogniser?.stop();
  });
</script>

<span class="wrap">
  <button
    type="button"
    class="mic"
    class:on={phase === 'recording'}
    disabled={phase === 'working'}
    aria-label={t(phase === 'recording' ? 'mic.stop' : 'mic.start')}
    onclick={toggle}
  >
    <Icon name="mic" />
  </button>
  {#if phase !== 'idle' || msg || ask}
    <span class="note" role="status">
      {#if ask}
        {t('mic.browserNotice')}
        <Button onclick={useBrowser}>{t('common.yes')}</Button>
        <Button variant="ghost" onclick={() => (ask = false)}>{t('common.no')}</Button>
      {:else}
        {phase === 'recording' ? t('mic.listening') : phase === 'working' ? t('mic.working') : msg}
      {/if}
    </span>
  {/if}
</span>

<style>
  .wrap {
    position: relative;
    display: inline-flex;
  }
  .mic {
    min-inline-size: var(--touch);
    min-block-size: var(--touch);
    border: 0;
    border-radius: 50%;
    background: var(--c-primary-50);
    color: var(--c-primary);
    cursor: pointer;
    display: grid;
    place-items: center;
  }
  .on {
    background: #b42318;
    color: #fff;
  }
  .note {
    position: absolute;
    inset-block-end: calc(100% + 8px);
    inset-inline-end: 0;
    inline-size: 240px;
    padding: var(--space-3);
    border-radius: 12px;
    background: #fff;
    box-shadow: var(--shadow-card);
    font-size: 0.9rem;
  }
</style>
