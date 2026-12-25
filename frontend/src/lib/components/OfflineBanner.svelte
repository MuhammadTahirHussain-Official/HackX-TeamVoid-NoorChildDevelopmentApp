<script lang="ts">
  import { t } from '$lib/i18n/i18n.svelte';
  let online = $state(typeof navigator === 'undefined' ? true : navigator.onLine);
</script>

<svelte:window ononline={() => (online = true)} onoffline={() => (online = false)} />
{#if !online}
  <div class="offline" role="status">{t('offline.banner')}</div>
{/if}

<style>
  .offline {
    background: #fff1de;
    color: #6b3b00;
    padding: var(--space-2) var(--space-4);
    text-align: center;
    font-weight: 600;
  }
</style>
