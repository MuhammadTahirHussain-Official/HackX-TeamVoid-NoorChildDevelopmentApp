<script lang="ts">
  import { t } from '$lib/i18n/i18n.svelte';
  import EmptyState from './EmptyState.svelte';
  let { titleKey }: { titleKey: string } = $props();
</script>

<div class="page">
  <h1>{t(titleKey)}</h1>
  <EmptyState>{t('common.comingSoon')}</EmptyState>
</div>
