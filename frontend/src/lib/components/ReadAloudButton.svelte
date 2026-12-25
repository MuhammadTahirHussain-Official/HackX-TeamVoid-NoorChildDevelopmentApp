<script lang="ts">
  /** Plays recorded Urdu narration when available (ASSETS_NEEDED.md); TTS wiring arrives in P11. */
  import { t } from '$lib/i18n/i18n.svelte';
  import Icon from './Icon.svelte';
  let { src = null }: { src?: string | null } = $props();
  let msg = $state('');
  let audio: HTMLAudioElement | null = null;
  function play() {
    if (!src) {
      msg = t('readAloud.unavailable');
      return;
    }
    audio ??= new Audio(src);
    void audio.play().catch(() => (msg = t('readAloud.unavailable')));
  }
</script>

<button type="button" class="ra" aria-label={t('readAloud.label')} onclick={play}>
  <Icon name="speaker" />
</button>
{#if msg}<span class="muted small" role="status">{msg}</span>{/if}

<style>
  .ra {
    min-inline-size: var(--touch);
    min-block-size: var(--touch);
    border-radius: 50%;
    border: 0;
    background: var(--c-primary-50);
    color: var(--c-primary);
    cursor: pointer;
    display: inline-grid;
    place-items: center;
  }
  .small {
    font-size: 0.8rem;
  }
</style>
