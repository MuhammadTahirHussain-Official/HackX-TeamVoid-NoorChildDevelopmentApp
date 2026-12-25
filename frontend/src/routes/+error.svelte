<script lang="ts">
  import { page } from '$app/state';
  import { t } from '$lib/i18n/i18n.svelte';
  import EmptyState from '$components/EmptyState.svelte';
  import Button from '$components/Button.svelte';
</script>

<main class="page">
  <EmptyState title={page.status === 404 ? t('error.notFound') : t('error.generic')}>
    <Button href="/">{t('common.back')}</Button>
  </EmptyState>
</main>
