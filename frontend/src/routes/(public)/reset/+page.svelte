<script lang="ts">
  import { page } from '$app/state';
  import { api, asProblem } from '$lib/api/client';
  import { problemMessage } from '$lib/errors';
  import { t } from '$lib/i18n/i18n.svelte';
  import AuthCard from '$components/AuthCard.svelte';
  import Button from '$components/Button.svelte';
  import Field from '$components/Field.svelte';
  let password = $state('');
  let done = $state(false);
  let error = $state<string | null>(null);
  async function submit(e: SubmitEvent) {
    e.preventDefault();
    const token = page.url.searchParams.get('token') ?? '';
    const { error: err, response } = await api.POST('/api/v1/auth/password/reset', {
      body: { token, password }
    });
    if (response.ok) done = true;
    else error = problemMessage(asProblem(err, response.status));
  }
</script>

<AuthCard title={t('auth.reset.title')}>
  {#if done}
    <p role="status">{t('auth.reset.done')}</p>
    <Button href="/login">{t('auth.login.title')}</Button>
  {:else}
    <form class="stack" onsubmit={submit}>
      <Field
        label={t('auth.field.newPassword')}
        type="password"
        autocomplete="new-password"
        bind:value={password}
        hint={t('auth.password.hint')}
        required
      />
      {#if error}<p role="alert" class="err">{error}</p>{/if}
      <Button type="submit" block>{t('auth.reset.submit')}</Button>
    </form>
  {/if}
</AuthCard>

<style>
  .err {
    color: var(--c-urgent);
  }
</style>
