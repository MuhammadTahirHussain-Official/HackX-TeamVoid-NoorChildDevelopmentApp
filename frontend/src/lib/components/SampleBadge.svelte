<script lang="ts">
  /** Shown on any content with review_status=sample_unapproved in non-production builds. */
  import { t } from '$lib/i18n/i18n.svelte';
  import { showSampleBadges } from '$lib/env';
  let { status = 'sample_unapproved' }: { status?: string } = $props();
</script>

{#if status === 'sample_unapproved' && showSampleBadges}
  <span class="sample" data-testid="sample-badge">{t('sample.badge')}</span>
{/if}

<style>
  .sample {
    display: inline-block;
    font-size: 0.75rem;
    font-weight: 600;
    padding: 2px 8px;
    border-radius: 6px;
    border: 1px dashed var(--c-warn);
    color: #8a4c00;
    background: #fff8ec;
  }
</style>
