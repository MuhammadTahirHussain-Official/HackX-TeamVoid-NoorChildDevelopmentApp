<script lang="ts">
  import { onMount } from 'svelte';
  import { goto } from '$app/navigation';
  import { api, asProblem, type Schemas } from '$lib/api/client';
  import { problemMessage } from '$lib/errors';
  import { t } from '$lib/i18n/i18n.svelte';
  import { household, loadHousehold, type Member } from '$lib/stores/household.svelte';
  import { toasts } from '$lib/stores/toast.svelte';
  import Avatar from '$components/Avatar.svelte';
  import Badge from '$components/Badge.svelte';
  import Button from '$components/Button.svelte';
  import Card from '$components/Card.svelte';
  import EmptyState from '$components/EmptyState.svelte';
  import Sheet from '$components/Sheet.svelte';
  import AddMember from '$components/household/AddMember.svelte';
  import InviteShare from '$components/household/InviteShare.svelte';

  type Invite = Schemas['InviteListOut'];
  type Confirm = {
    kind: 'notice' | 'safety' | 'remove' | 'leave' | 'cancel' | 'object' | 'primary';
    member?: Member;
  };

  let members = $state<Member[]>([]);
  let invites = $state<Invite[]>([]);
  let addOpen = $state(false);
  let shared = $state<Invite | null>(null);
  let shareOpen = $state(false);
  let missing = $state(false);
  let confirm = $state<Confirm | null>(null);
  let confirmOpen = $state(false);
  let error = $state<string | null>(null);
  let busy = $state(false);

  const hid = $derived(household.current?.id ?? '');
  const me = $derived(members.find((m) => m.is_me));
  const guardian = $derived(household.isGuardian);
  const otherGuardians = $derived(
    members.filter(
      (m) => !m.is_me && m.status === 'active' && m.account_state === 'active' && isGuardianRole(m)
    )
  );
  const lastGuardian = $derived(guardian && otherGuardians.length === 0);

  function isGuardianRole(m: Member): boolean {
    return m.household_role === 'primary_guardian' || m.household_role === 'co_guardian';
  }

  function roleLabel(m: Member): string {
    if (m.account_state === 'offline') return t('family.role.offline');
    if (m.account_state === 'proxy') return t('family.role.proxy');
    return isGuardianRole(m) ? t('family.role.parent') : t('family.role.caregiver');
  }

  onMount(load);
  // However the box is closed (done, X, a tap beside it), a new invite is on the page afterwards.
  let wasOpen = false;
  $effect(() => {
    if (wasOpen && !addOpen) void load();
    wasOpen = addOpen;
  });

  async function load() {
    if (!hid) return;
    missing = false;
    const res = await api.GET('/api/v1/households/{hid}/members', { params: { path: { hid } } });
    if (res.data) members = res.data;
    else missing = true;
    if (guardian) {
      const inv = await api.GET('/api/v1/households/{hid}/invites', { params: { path: { hid } } });
      if (inv.data) invites = inv.data;
      else missing = true;
    }
  }

  function ask(c: Confirm) {
    confirm = c;
    error = null;
    confirmOpen = true;
  }

  async function run() {
    if (!confirm) return;
    busy = true;
    error = null;
    const mid = confirm.member?.id ?? '';
    const path = { hid, mid };
    let res: { error?: unknown; response: Response };
    switch (confirm.kind) {
      case 'notice':
      case 'safety':
      case 'remove':
        res = await api.POST('/api/v1/households/{hid}/members/{mid}/removal', {
          params: { path },
          body: { mode: confirm.kind === 'safety' ? 'safety' : 'notice' }
        });
        break;
      case 'cancel':
        res = await api.DELETE('/api/v1/households/{hid}/members/{mid}/removal', { params: { path } });
        break;
      case 'object':
        res = await api.POST('/api/v1/households/{hid}/members/{mid}/removal/objection', {
          params: { path }
        });
        break;
      case 'primary':
        res = await api.POST('/api/v1/households/{hid}/primary-transfer', {
          params: { path: { hid } },
          body: { member_id: mid }
        });
        break;
      case 'leave':
        res = await api.POST('/api/v1/households/{hid}/leave', { params: { path: { hid } } });
        break;
    }
    busy = false;
    if (!res.response.ok) {
      error = problemMessage(asProblem(res.error, res.response.status));
      return;
    }
    confirmOpen = false;
    toasts.show(t('toast.saved'));
    if (confirm.kind === 'leave') {
      household.reset();
      await goto('/onboarding');
      return;
    }
    await loadHousehold();
    await load();
  }

  async function revoke(inv: Invite) {
    const { response } = await api.DELETE('/api/v1/households/{hid}/invites/{iid}', {
      params: { path: { hid, iid: inv.id } }
    });
    if (response.ok) invites = invites.filter((i) => i.id !== inv.id);
  }

  function date(iso: string | null | undefined): string {
    return iso ? new Date(iso).toLocaleDateString() : '';
  }
</script>

<section class="page stack" data-testid="family">
  <header class="row between">
    <h1>{t('family.title')}</h1>
    {#if guardian}<Button variant="accent" onclick={() => (addOpen = true)} data-testid="family-add">
        {t('family.add')}
      </Button>{/if}
  </header>

  {#if me?.status === 'removal_pending'}
    <Card>
      <div class="stack" role="status" data-testid="my-notice">
        <p>{t('family.myNotice', { date: date(me.removal_effective_at) })}</p>
        <Button
          variant="primary"
          onclick={() => ask({ kind: 'object', member: me })}
          data-testid="object-removal"
        >
          {t('family.object')}
        </Button>
        <a href="/privacy">{t('family.exportMine')}</a>
      </div>
    </Card>
  {/if}

  <nav class="row links" aria-label={t('family.title')}>
    <Button href="/child" variant="ghost" data-testid="link-child">{t('child.title')}</Button>
    <Button href="/routines" variant="ghost" data-testid="link-routines">{t('routine.title')}</Button>
  </nav>

  {#if missing}
    <p role="alert">{t('error.generic')}</p>
    <Button variant="ghost" onclick={load}>{t('common.retry')}</Button>
  {:else if members.length === 0}
    <EmptyState title={t('common.loading')} />
  {/if}
  <ul class="members stack">
    {#each members as m (m.id)}
      <li>
        <Card>
          <div class="row member" data-testid="member-{m.display_name}">
            <Avatar name={m.display_name} avatar={m.relationship} size={48} />
            <div class="grow">
              <p class="name">
                <strong>{m.display_name}</strong>
                {#if m.is_me}<Badge tone="muted">{t('family.you')}</Badge>{/if}
              </p>
              <p class="muted small">{roleLabel(m)} · {t(`relationship.${m.relationship}`)}</p>
              {#if m.household_role === 'primary_guardian'}<Badge tone="info">
                  {t('family.primary')}
                </Badge>{/if}
              {#if m.status === 'removal_pending'}
                <Badge tone="warn">{t('family.pending', { date: date(m.removal_effective_at) })}</Badge>
              {/if}
              {#if m.removal_objected && m.status === 'active'}<Badge tone="muted">
                  {t('family.objected')}
                </Badge>{/if}
            </div>
          </div>
          {#if guardian && !m.is_me && me?.status === 'active'}
            <details class="manage" open={m.status === 'removal_pending'}>
              <summary>{t('family.manage')}</summary>
              <div class="actions row">
                {#if isGuardianRole(m) && m.account_state === 'active'}
                  {#if m.status === 'removal_pending'}
                    <Button variant="ghost" onclick={() => ask({ kind: 'cancel', member: m })}>
                      {t('family.cancelNotice')}
                    </Button>
                  {:else}
                    {#if m.household_role !== 'primary_guardian'}
                      <Button variant="ghost" onclick={() => ask({ kind: 'primary', member: m })}>
                        {t('family.makePrimary')}
                      </Button>
                    {/if}
                    <Button
                      variant="ghost"
                      onclick={() => ask({ kind: 'notice', member: m })}
                      data-testid="notice-{m.display_name}"
                    >
                      {t('family.removeNotice')}
                    </Button>
                  {/if}
                  <Button
                    variant="danger"
                    onclick={() => ask({ kind: 'safety', member: m })}
                    data-testid="safety-{m.display_name}"
                  >
                    {t('family.safety')}
                  </Button>
                {:else}
                  <Button
                    variant="ghost"
                    onclick={() => ask({ kind: 'remove', member: m })}
                    data-testid="remove-{m.display_name}"
                  >
                    {t('family.remove')}
                  </Button>
                {/if}
              </div>
            </details>
          {/if}
        </Card>
      </li>
    {/each}
  </ul>

  {#if guardian && invites.length > 0}
    <Card>
      <h2>{t('family.invites')}</h2>
      <ul class="stack plain">
        {#each invites as inv (inv.id)}
          <li class="row between">
            <span>
              {inv.proposed_name ?? t(`relationship.${inv.proposed_relationship}`)}
              <Badge tone="muted">{t('family.role.invited')}</Badge>
              <span class="muted small block">{t('invite.expires', { date: date(inv.expires_at) })}</span>
              {#if !inv.code}<span class="muted small block">{t('invite.noLink')}</span>{/if}
            </span>
            <span class="row">
              {#if inv.code}
                <Button
                  onclick={() => {
                    shared = inv;
                    shareOpen = true;
                  }}
                  data-testid="invite-show"
                >
                  {t('invite.showLink')}
                </Button>
              {/if}
              <Button variant="ghost" onclick={() => revoke(inv)}>{t('family.revoke')}</Button>
            </span>
          </li>
        {/each}
      </ul>
    </Card>
  {/if}

  <Card>
    <h2>{t('family.leave.title')}</h2>
    {#if lastGuardian}
      <p class="muted" data-testid="leave-disabled-reason">{t('family.leave.lastGuardian')}</p>
    {:else}
      <p class="muted">{t('family.leave.body')}</p>
    {/if}
    <Button
      variant="ghost"
      disabled={lastGuardian}
      onclick={() => ask({ kind: 'leave' })}
      data-testid="leave"
    >
      {t('family.leave.button')}
    </Button>
  </Card>
</section>

<Sheet bind:open={addOpen} title={t('family.add')}>
  {#if hid}
    <AddMember
      {hid}
      kinds={otherGuardians.length > 0 || members.some((m) => m.account_state === 'proxy')
        ? ['helper', 'offline']
        : undefined}
      ondone={() => (addOpen = false)}
    />
  {/if}
</Sheet>

<Sheet bind:open={shareOpen} title={t('invite.showLink')}>
  {#if shared?.code}<InviteShare code={shared.code} expiresAt={shared.expires_at} />{/if}
</Sheet>

<Sheet bind:open={confirmOpen} title={confirm ? t(`family.confirm.${confirm.kind}.title`) : ''}>
  {#if confirm}
    <div class="stack" data-testid="confirm-sheet">
      <p>{t(`family.confirm.${confirm.kind}.body`, { name: confirm.member?.display_name ?? '' })}</p>
      {#if error}<p class="err" role="alert">{error}</p>{/if}
      <Button
        variant={confirm.kind === 'safety' ? 'danger' : 'primary'}
        block
        disabled={busy}
        onclick={run}
        data-testid="confirm-yes"
      >
        {t(`family.confirm.${confirm.kind}.yes`)}
      </Button>
      <Button variant="ghost" block onclick={() => (confirmOpen = false)}>{t('common.cancel')}</Button>
    </div>
  {/if}
</Sheet>

<style>
  .manage summary {
    min-block-size: var(--touch);
    align-content: center;
    color: var(--c-muted);
    font-size: 0.9rem;
    cursor: pointer;
  }
  .between {
    justify-content: space-between;
    align-items: center;
    flex-wrap: wrap;
    gap: var(--space-2);
  }
  .members,
  .plain {
    list-style: none;
    padding: 0;
    margin: 0;
  }
  .member {
    gap: var(--space-3);
    align-items: flex-start;
  }
  .grow {
    flex: 1;
  }
  .name {
    margin: 0;
    display: flex;
    gap: var(--space-2);
    align-items: center;
    flex-wrap: wrap;
  }
  .small {
    font-size: 0.88rem;
    margin: 0;
  }
  .block {
    display: block;
  }
  .actions {
    flex-wrap: wrap;
    gap: var(--space-2);
    margin-block-start: var(--space-2);
  }
  .err {
    color: var(--c-urgent);
    margin: 0;
  }
</style>
