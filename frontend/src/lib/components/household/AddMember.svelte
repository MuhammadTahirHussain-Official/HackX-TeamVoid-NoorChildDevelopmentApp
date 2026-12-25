<script lang="ts">
  import { api, asProblem, type Schemas } from '$lib/api/client';
  import { problemMessage } from '$lib/errors';
  import { t } from '$lib/i18n/i18n.svelte';
  import Button from '$components/Button.svelte';
  import Field from '$components/Field.svelte';
  import InviteShare from './InviteShare.svelte';

  type Kind = 'parent' | 'helper' | 'offline' | 'proxy';
  type Rel = Schemas['InviteIn']['relationship'];
  let {
    hid,
    kinds = ['parent', 'helper', 'offline', 'proxy'],
    ondone
  }: { hid: string; kinds?: Kind[]; ondone?: () => void } = $props();

  const RELS: Rel[] = [
    'mother',
    'father',
    'grandmother',
    'grandfather',
    'aunt',
    'uncle',
    'older_sibling',
    'nanny_helper',
    'guardian',
    'other'
  ];
  let kind = $state<Kind | null>(null);
  let relationship = $state<Rel>('father');
  let name = $state('');
  let error = $state<string | null>(null);
  let busy = $state(false);
  let created = $state<{ code: string; expires_at: string } | null>(null);
  let added = $state(false);

  function pick(k: Kind) {
    kind = k;
    relationship = k === 'parent' || k === 'proxy' ? 'father' : 'grandmother';
    error = null;
  }

  async function submit(e: SubmitEvent) {
    e.preventDefault();
    if (!kind) return;
    busy = true;
    error = null;
    if (kind === 'parent' || kind === 'helper') {
      const {
        data,
        error: err,
        response
      } = await api.POST('/api/v1/households/{hid}/invites', {
        params: { path: { hid } },
        body: {
          role: kind === 'parent' ? 'co_guardian' : 'caregiver',
          relationship,
          channel: 'copy_link',
          proposed_name: name.trim() || null
        }
      });
      if (data) created = { code: data.code, expires_at: data.expires_at };
      else error = problemMessage(asProblem(err, response.status));
    } else {
      const {
        data,
        error: err,
        response
      } = await api.POST('/api/v1/households/{hid}/members/offline', {
        params: { path: { hid } },
        body: {
          display_name: name.trim(),
          relationship,
          role: kind === 'proxy' ? 'co_guardian' : 'caregiver'
        }
      });
      if (data) added = true;
      else error = problemMessage(asProblem(err, response.status));
    }
    busy = false;
    if (added) ondone?.();
  }
</script>

{#if created}
  <InviteShare code={created.code} expiresAt={created.expires_at} />
  <Button variant="ghost" block onclick={() => ondone?.()}>{t('common.done')}</Button>
{:else if added}
  <p role="status">{t('member.offline.added')}</p>
{:else if !kind}
  <div class="stack" role="group" aria-label={t('member.add.choose')}>
    {#each kinds as k (k)}
      <button type="button" class="choice" onclick={() => pick(k)} data-testid="add-{k}">
        <strong>{t(`member.add.${k}.title`)}</strong>
        <span class="muted">{t(`member.add.${k}.body`)}</span>
      </button>
    {/each}
  </div>
{:else}
  <form class="stack" onsubmit={submit}>
    <p><strong>{t(`member.add.${kind}.title`)}</strong></p>
    <Field
      label={kind === 'offline' || kind === 'proxy' ? t('member.field.name') : t('member.field.nameOptional')}
      bind:value={name}
      maxlength={60}
      required={kind === 'offline' || kind === 'proxy'}
      data-testid="member-name"
    />
    <div>
      <label for="rel">{t('member.field.relationship')}</label>
      <select id="rel" bind:value={relationship} data-testid="member-relationship">
        {#each RELS as r (r)}<option value={r}>{t(`relationship.${r}`)}</option>{/each}
      </select>
    </div>
    {#if kind === 'helper'}<p class="muted small">{t('member.add.helper.age')}</p>{/if}
    {#if error}<p class="err" role="alert">{error}</p>{/if}
    <Button type="submit" variant="accent" block disabled={busy} data-testid="member-submit">
      {kind === 'offline' || kind === 'proxy' ? t('member.add.save') : t('member.add.createInvite')}
    </Button>
    <Button variant="ghost" block onclick={() => (kind = null)}>{t('common.back')}</Button>
  </form>
{/if}

<style>
  .choice {
    display: grid;
    gap: var(--space-1);
    text-align: start;
    padding: var(--space-3);
    border-radius: var(--radius-md);
    border: 1px solid var(--c-primary-50);
    background: var(--c-surface-solid, #fff);
    min-block-size: var(--touch);
    cursor: pointer;
    font: inherit;
    color: inherit;
  }
  .choice:hover,
  .choice:focus-visible {
    border-color: var(--c-primary);
  }
  select {
    inline-size: 100%;
  }
  .err {
    color: var(--c-urgent);
    margin: 0;
  }
  .small {
    font-size: 0.85rem;
    margin: 0;
  }
</style>
