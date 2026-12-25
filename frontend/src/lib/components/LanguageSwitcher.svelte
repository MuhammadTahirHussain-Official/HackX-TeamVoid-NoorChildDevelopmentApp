<script lang="ts">
  import { LANGUAGE_NAMES, LOCALES, i18n, setLocale, t, type Locale } from '$lib/i18n/i18n.svelte';
  let { onchange }: { onchange?: (l: Locale) => void } = $props();
  async function pick(l: Locale) {
    await setLocale(l);
    onchange?.(l);
  }
</script>

<div class="switcher" role="group" aria-label={t('lang.switcher')}>
  {#each LOCALES as l (l)}
    <button
      type="button"
      class:active={i18n.locale === l}
      aria-pressed={i18n.locale === l}
      lang={l}
      dir={l === 'ur' ? 'rtl' : 'ltr'}
      onclick={() => pick(l)}
    >
      {LANGUAGE_NAMES[l]}
    </button>
  {/each}
</div>

<style>
  .switcher {
    display: inline-flex;
    gap: 2px;
    background: var(--c-primary-50);
    border-radius: 999px;
    padding: 3px;
  }
  button {
    min-block-size: 36px;
    padding-inline: var(--space-3);
    border: 0;
    border-radius: 999px;
    background: transparent;
    color: var(--c-primary-700);
    cursor: pointer;
    font-weight: 600;
  }
  button[lang='ur'] {
    font-family: var(--font-urdu);
  }
  .active {
    background: #fff;
    box-shadow: var(--shadow-card);
  }
</style>
