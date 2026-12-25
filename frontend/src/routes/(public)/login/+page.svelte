<script lang="ts">
  import { goto } from '$app/navigation';
  import { page } from '$app/state';
  import { api, asProblem } from '$lib/api/client';
  import { problemMessage } from '$lib/errors';
  import { t } from '$lib/i18n/i18n.svelte';
  import { signedIn } from '$lib/stores/session.svelte';
  import AuthCard from '$components/AuthCard.svelte';
  import Button from '$components/Button.svelte';
  import Field from '$components/Field.svelte';

  let email = $state('');
  let password = $state('');
  let error = $state<string | null>(null);
  let busy = $state(false);

  function safeNext(): string {
    const next = page.url.searchParams.get('next') ?? '/today';
    // Settings-like pages are never the first thing after signing in; links from a notification carry a query and stay.
    if (next === '/privacy' || next === '/settings') return '/today';
    return next.startsWith('/') && !next.startsWith('//') ? next : '/today';
  }

  async function submit(e: SubmitEvent) {
    e.preventDefault();
    busy = true;
    error = null;
    const {
      data,
      error: err,
      response
    } = await api.POST('/api/v1/auth/login', { body: { email, password } });
    busy = false;
    if (data) {
      await signedIn(data);
      await goto(safeNext());
    } else {
      error = problemMessage(asProblem(err, response?.status));
    }
  }
</script>

<AuthCard title={t('auth.login.title')}>
  <form class="stack" onsubmit={submit} novalidate>
    <Field label={t('auth.field.email')} type="email" autocomplete="email" bind:value={email} required />
    <Field
      label={t('auth.field.password')}
      type="password"
      autocomplete="current-password"
      bind:value={password}
      required
    />
    {#if error}<p class="err" role="alert">{error}</p>{/if}
    <Button type="submit" block disabled={busy}>{busy ? t('common.loading') : t('auth.login.submit')}</Button>
  </form>
  <p class="row links">
    <a href="/forgot">{t('auth.forgot.link')}</a> · <a href="/register">{t('auth.register.link')}</a>
  </p>
</AuthCard>

<style>
  .err {
    color: var(--c-urgent);
    margin: 0;
  }
</style>
