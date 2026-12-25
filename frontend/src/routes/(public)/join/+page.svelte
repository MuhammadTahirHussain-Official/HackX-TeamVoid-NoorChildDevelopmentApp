<script lang="ts">
  import { onMount } from 'svelte';
  import { goto } from '$app/navigation';
  import { page } from '$app/state';
  import { api, asProblem, type Schemas } from '$lib/api/client';
  import { problemMessage } from '$lib/errors';
  import { t } from '$lib/i18n/i18n.svelte';
  import { restoreSession, session } from '$lib/stores/session.svelte';
  import { loadHousehold, pendingInvite, setPendingInvite } from '$lib/stores/household.svelte';
  import AuthCard from '$components/AuthCard.svelte';
  import Button from '$components/Button.svelte';
  import Field from '$components/Field.svelte';

  let code = $state('');
  let preview = $state<Schemas['InvitePreviewOut'] | null>(null);
  let confirm16 = $state(false);
  let error = $state<string | null>(null);
  let busy = $state(false);
  let ready = $state(false);

  onMount(async () => {
    code = (page.url.searchParams.get('code') ?? pendingInvite() ?? '').toUpperCase();
    await restoreSession();
    ready = true;
    if (code && !session.user) setPendingInvite(code);
    if (code && session.user) await lookup();
  });

  async function lookup(e?: SubmitEvent) {
    e?.preventDefault();
    error = null;
    preview = null;
    const {
      data,
      error: err,
      response
    } = await api.GET('/api/v1/invites/{code}', {
      params: { path: { code: code.trim() } }
    });
    if (data) preview = data;
    else {
      error = problemMessage(asProblem(err, response.status));
      if (response.status === 404 || response.status === 410) setPendingInvite(null);
    }
  }

  async function accept() {
    busy = true;
    error = null;
    const {
      data,
      error: err,
      response
    } = await api.POST('/api/v1/invites/{code}/accept', {
      params: { path: { code: code.trim() } },
      body: { confirm_16_plus: confirm16 }
    });
    busy = false;
    if (!data) {
      error = problemMessage(asProblem(err, response.status));
      return;
    }
    setPendingInvite(null);
    await loadHousehold();
    await goto('/onboarding');
  }

  const next = $derived(`/join?code=${encodeURIComponent(code)}`);
</script>

<AuthCard title={t('join.title')}>
  {#if !ready}
    <p class="muted" aria-busy="true">{t('common.loading')}</p>
  {:else if !session.user}
    <p>{t('join.signInFirst')}</p>
    <Button href={`/login?next=${encodeURIComponent(next)}`} variant="primary" block>
      {t('auth.login.title')}
    </Button>
    <Button href="/register" variant="accent" block>{t('auth.register.link')}</Button>
  {:else if preview}
    <div class="stack" data-testid="join-preview">
      <p>
        {t('join.invitedBy', {
          name: preview.invited_by,
          role: t(`role.${preview.proposed_role}`),
          relationship: t(`relationship.${preview.proposed_relationship}`)
        })}
      </p>
      {#if preview.requires_age_attestation}
        <label class="row check">
          <input type="checkbox" bind:checked={confirm16} data-testid="confirm-16" />
          {t('join.confirm16')}
        </label>
      {/if}
      {#if error}<p class="err" role="alert">{error}</p>{/if}
      <Button
        variant="accent"
        block
        disabled={busy || (preview.requires_age_attestation && !confirm16)}
        onclick={accept}
        data-testid="join-accept"
      >
        {t('join.accept')}
      </Button>
    </div>
  {:else}
    <form class="stack" onsubmit={lookup}>
      <Field
        label={t('join.code')}
        bind:value={code}
        autocomplete="off"
        maxlength={12}
        required
        data-testid="join-code"
      />
      {#if error}<p class="err" role="alert" data-testid="join-error">{error}</p>{/if}
      <Button type="submit" variant="primary" block>{t('common.continue')}</Button>
    </form>
  {/if}
</AuthCard>

<style>
  .check {
    gap: var(--space-2);
    align-items: flex-start;
  }
  .check input {
    inline-size: 22px;
    block-size: 22px;
    flex: none;
  }
  .err {
    color: var(--c-urgent);
    margin: 0;
  }
</style>
