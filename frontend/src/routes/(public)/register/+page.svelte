<script lang="ts">
  import { goto } from '$app/navigation';
  import { api, asProblem } from '$lib/api/client';
  import { problemMessage } from '$lib/errors';
  import { i18n, t } from '$lib/i18n/i18n.svelte';
  import { signedIn } from '$lib/stores/session.svelte';
  import AuthCard from '$components/AuthCard.svelte';
  import Button from '$components/Button.svelte';
  import Field from '$components/Field.svelte';

  type AgeBand = '16-17' | '18-24' | '25-34' | '35-44' | '45+';
  const bands: AgeBand[] = ['16-17', '18-24', '25-34', '35-44', '45+'];
  let displayName = $state('');
  let email = $state('');
  let password = $state('');
  let ageBand = $state<AgeBand | ''>('');
  let error = $state<string | null>(null);
  let done = $state(false);
  let taken = $state(false);
  let busy = $state(false);
  const tooShort = $derived(password.length > 0 && [...password].length < 10);

  async function submit(e: SubmitEvent) {
    e.preventDefault();
    if (!ageBand) {
      error = t('auth.error.age_band');
      return;
    }
    busy = true;
    error = null;
    taken = false;
    const {
      data,
      error: err,
      response
    } = await api.POST('/api/v1/auth/register', {
      body: { display_name: displayName, email, password, age_band: ageBand, locale: i18n.locale }
    });
    if (data?.message_key === 'auth.register.ready') {
      // Local demo without email confirmation: go straight in.
      const login = await api.POST('/api/v1/auth/login', { body: { email, password } });
      if (login.data) {
        await signedIn(login.data);
        await goto('/today');
        return;
      }
    }
    busy = false;
    if (response.ok) done = true;
    else {
      const problem = asProblem(err, response.status);
      taken = problem?.code === 'email_exists';
      error = problemMessage(problem);
    }
  }
</script>

<AuthCard title={t('auth.register.title')}>
  {#if done}
    <p role="status" data-testid="register-done">{t('auth.register.checkEmail')}</p>
    {#if import.meta.env.DEV}
      <a href="http://localhost:8025" target="_blank" rel="noopener">{t('auth.register.localMail')}</a>
    {/if}
    <a href="/login">{t('auth.login.title')}</a>
  {:else}
    <form class="stack" onsubmit={submit} novalidate>
      <Field
        label={t('auth.field.name')}
        autocomplete="name"
        bind:value={displayName}
        required
        maxlength={60}
      />
      <Field label={t('auth.field.email')} type="email" autocomplete="email" bind:value={email} required />
      <Field
        label={t('auth.field.password')}
        type="password"
        autocomplete="new-password"
        bind:value={password}
        required
        hint={t('auth.password.hint')}
        error={tooShort ? t('auth.error.password_too_short') : null}
      />
      <div>
        <label for="age">{t('auth.field.ageBand')}</label>
        <select id="age" bind:value={ageBand} required>
          <option value="" disabled>{t('auth.field.choose')}</option>
          {#each bands as b (b)}<option value={b}>{b}</option>{/each}
        </select>
        <p class="muted small">{t('auth.field.ageHint')}</p>
      </div>
      {#if error}<p class="err" role="alert">{error}</p>{/if}
      {#if taken}
        <p data-testid="email-taken">
          <a href="/login">{t('auth.login.title')}</a> · <a href="/forgot">{t('auth.forgot.link')}</a>
        </p>
      {/if}
      <Button type="submit" variant="accent" block disabled={busy}>{t('auth.register.submit')}</Button>
    </form>
    <p><a href="/login">{t('auth.login.haveAccount')}</a></p>
  {/if}
</AuthCard>

<style>
  .err {
    color: var(--c-urgent);
    margin: 0;
  }
  select {
    inline-size: 100%;
  }
  .small {
    font-size: 0.85rem;
    margin: var(--space-1) 0 0;
  }
</style>
