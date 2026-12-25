<script lang="ts">
  /** Static offline urgent-signs card (D-35). Text is an app template, never LLM output. */
  import { t } from '$lib/i18n/i18n.svelte';
  import SafetyCard from '$components/SafetyCard.svelte';
  const signs = [
    'urgent.sign.breathing',
    'urgent.sign.seizure',
    'urgent.sign.unresponsive',
    'urgent.sign.injury',
    'urgent.sign.lossSkills',
    'urgent.sign.harm'
  ];
</script>

<main class="page stack">
  <SafetyCard variant="urgent" title={t('safety.urgent.title')} body={t('urgent.intro')} />
  <ul class="signs">
    {#each signs as s (s)}<li>{t(s)}</li>{/each}
  </ul>
  <p><strong>{t('urgent.action')}</strong></p>
</main>

<style>
  .signs {
    padding-inline-start: var(--space-5);
    display: grid;
    gap: var(--space-2);
  }
</style>
