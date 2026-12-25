<script lang="ts">
  import { onMount } from 'svelte';
  import { page } from '$app/state';
  import { api, asProblem } from '$lib/api/client';
  import { problemMessage } from '$lib/errors';
  import { t } from '$lib/i18n/i18n.svelte';
  import AuthCard from '$components/AuthCard.svelte';
  import Button from '$components/Button.svelte';

  let status = $state<'working' | 'done' | 'error'>('working');
  let error = $state('');
  onMount(async () => {
    const token = page.url.searchParams.get('token') ?? '';
    const { error: err, response } = await api.POST('/api/v1/auth/verify', { body: { token } });
    if (response.ok) status = 'done';
    else {
      status = 'error';
      error = problemMessage(asProblem(err, response.status));
    }
  });
</script>

<AuthCard title={t('auth.verify.title')}>
  {#if status === 'working'}<p>{t('common.loading')}</p>
  {:else if status === 'done'}
    <p role="status" data-testid="verify-done">{t('auth.verify.done')}</p>
    <Button href="/login">{t('auth.login.title')}</Button>
  {:else}<p role="alert">{error}</p>{/if}
</AuthCard>
