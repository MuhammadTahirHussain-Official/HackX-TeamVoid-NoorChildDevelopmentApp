<script lang="ts">
  /** "Your child · Step 2 of 8" with a bar: where a new parent is in the setup. */
  import { t } from '$lib/i18n/i18n.svelte';
  import ProgressBar from './ProgressBar.svelte';
  let { part, n, total }: { part: string; n: number; total: number } = $props();
  const label = $derived(`${t(part)} · ${t('onboarding.progress', { step: n, total })}`);
</script>

<div data-testid="setup-step" data-step={n}>
  <p>{label}</p>
  <ProgressBar value={n} max={total} {label} />
</div>

<style>
  p {
    margin: 0 0 var(--space-2);
    color: var(--c-primary-700);
    font-weight: 650;
  }
</style>
