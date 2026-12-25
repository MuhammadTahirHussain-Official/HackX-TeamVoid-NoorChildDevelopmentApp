<script lang="ts">
  import { onMount } from 'svelte';
  import { api, asProblem, getAccessToken, type Schemas } from '$lib/api/client';
  import { problemMessage } from '$lib/errors';
  import { t } from '$lib/i18n/i18n.svelte';
  import { household } from '$lib/stores/household.svelte';
  import { toasts } from '$lib/stores/toast.svelte';
  import Badge from '$components/Badge.svelte';
  import Button from '$components/Button.svelte';
  import Card from '$components/Card.svelte';
  import Sheet from '$components/Sheet.svelte';
  import ConsentForm from '$components/household/ConsentForm.svelte';
  import SharingChoice from '$components/household/SharingChoice.svelte';

  type Req = Schemas['DataRequestOut'];
  type Activity = Schemas['ActivityOut'];
  let requests = $state<Req[]>([]);
  let activity = $state<Activity[]>([]);
  let error = $state<string | null>(null);
  let busy = $state(false);
  let deleteOpen = $state(false);
  const hid = $derived(household.current?.id ?? '');
  const open = $derived(requests.filter((r) => r.kind !== 'export'));

  onMount(load);

  async function load() {
    if (!hid) return;
    const [reqs, acts] = await Promise.all([
      api.GET('/api/v1/households/{hid}/data-requests', { params: { path: { hid } } }),
      api.GET('/api/v1/me/activity')
    ]);
    requests = reqs.data ?? [];
    activity = acts.data?.items ?? [];
  }

  async function exportData() {
    busy = true;
    error = null;
    const {
      data,
      error: err,
      response
    } = await api.POST('/api/v1/households/{hid}/data-requests', {
      params: { path: { hid } },
      body: { kind: 'export' }
    });
    busy = false;
    if (!data?.download_path) {
      error = problemMessage(asProblem(err, response.status));
      return;
    }
    const res = await fetch(data.download_path, {
      headers: { Authorization: `Bearer ${getAccessToken() ?? ''}` }
    });
    if (!res.ok) {
      error = t('error.generic');
      return;
    }
    const url = URL.createObjectURL(await res.blob());
    const a = document.createElement('a');
    a.href = url;
    a.download = 'nour-export.json';
    a.click();
    URL.revokeObjectURL(url);
    toasts.show(t('privacy.export.ready'));
    await load();
  }

  async function requestDeletion() {
    busy = true;
    error = null;
    const created = await api.POST('/api/v1/households/{hid}/data-requests', {
      params: { path: { hid } },
      body: { kind: 'delete_child' }
    });
    if (created.data) {
      await api.POST('/api/v1/data-requests/{rid}/confirm', { params: { path: { rid: created.data.id } } });
      deleteOpen = false;
    } else error = problemMessage(asProblem(created.error, created.response.status));
    busy = false;
    await load();
  }

  async function act(r: Req, action: 'object' | 'cancel') {
    const res =
      action === 'object'
        ? await api.POST('/api/v1/data-requests/{rid}/object', { params: { path: { rid: r.id } } })
        : await api.DELETE('/api/v1/data-requests/{rid}', { params: { path: { rid: r.id } } });
    if (!res.response.ok) error = problemMessage(asProblem(res.error, res.response.status));
    await load();
  }

  function date(iso: string | null | undefined): string {
    return iso ? new Date(iso).toLocaleDateString() : '';
  }
</script>

<section class="page stack" data-testid="privacy">
  <h1>{t('privacy.title')}</h1>
  <p class="muted">{t('privacy.intro')}</p>

  {#if hid}
    <Card>
      <h2>{t('privacy.consents.title')}</h2>
      <ConsentForm {hid} onsaved={() => toasts.show(t('toast.saved'))} />
    </Card>
    {#if household.isGuardian}
      <Card><SharingChoice {hid} onsaved={() => toasts.show(t('toast.saved'))} /></Card>
    {/if}

    <Card>
      <h2>{t('privacy.export.title')}</h2>
      <p class="muted">{t('privacy.export.body')}</p>
      <Button variant="primary" disabled={busy} onclick={exportData} data-testid="export">
        {t('privacy.export.button')}
      </Button>
    </Card>

    {#if household.isGuardian}
      <Card>
        <h2>{t('privacy.delete.title')}</h2>
        <p class="muted">{t('privacy.delete.body')}</p>
        <Button variant="danger" onclick={() => (deleteOpen = true)} data-testid="delete-child">
          {t('privacy.delete.button')}
        </Button>
        {#if open.length > 0}
          <ul class="plain stack">
            {#each open as r (r.id)}
              <li class="stack req" data-testid="request-{r.status}">
                <span>
                  {t(`privacy.request.${r.kind}`)}
                  <Badge tone={r.status === 'paused_objection' ? 'warn' : 'muted'}>
                    {t(`privacy.status.${r.status}`)}
                  </Badge>
                </span>
                {#if r.status === 'notice_period'}<span class="muted small">
                    {t('privacy.request.scheduled', { date: date(r.scheduled_for) })}
                  </span>{/if}
                {#if r.status === 'paused_objection'}<span class="muted small">
                    {t('privacy.request.paused')}
                  </span>{/if}
                <div class="row actions">
                  {#if !r.requested_by_me && r.status === 'notice_period'}
                    <Button variant="primary" onclick={() => act(r, 'object')} data-testid="object-request">
                      {t('privacy.request.object')}
                    </Button>
                  {/if}
                  {#if r.requested_by_me && ['pending_confirmation', 'notice_period', 'paused_objection'].includes(r.status)}
                    <Button variant="ghost" onclick={() => act(r, 'cancel')}>
                      {t('privacy.request.cancel')}
                    </Button>
                  {/if}
                </div>
              </li>
            {/each}
          </ul>
        {/if}
      </Card>
    {/if}
  {/if}

  {#if error}<p class="err" role="alert">{error}</p>{/if}

  <Card>
    <h2>{t('privacy.activity.title')}</h2>
    {#if activity.length === 0}
      <p class="muted">{t('privacy.activity.empty')}</p>
    {:else}
      <ul class="plain stack" data-testid="activity">
        {#each activity as a, i (i)}
          <li class="row between">
            <span>
              {t(`activity.${a.action}`) === `activity.${a.action}` ? a.action : t(`activity.${a.action}`)}
            </span>
            <span class="muted small">{new Date(a.occurred_at).toLocaleString()}</span>
          </li>
        {/each}
      </ul>
    {/if}
  </Card>

  <Card>
    <h2>{t('privacy.legal.title')}</h2>
    <ul class="plain stack">
      <li><a href="/privacy-notice">{t('landing.footer.privacy')}</a></li>
      <li><a href="/attribution">{t('landing.footer.attribution')}</a></li>
    </ul>
  </Card>
</section>

<Sheet bind:open={deleteOpen} title={t('privacy.delete.title')}>
  <div class="stack">
    <p>{t('privacy.delete.confirm')}</p>
    <Button variant="danger" block disabled={busy} onclick={requestDeletion} data-testid="delete-confirm">
      {t('privacy.delete.yes')}
    </Button>
    <Button variant="ghost" block onclick={() => (deleteOpen = false)}>{t('common.cancel')}</Button>
  </div>
</Sheet>

<style>
  .plain {
    list-style: none;
    padding: 0;
    margin: 0;
  }
  .between {
    justify-content: space-between;
    gap: var(--space-2);
  }
  .small {
    font-size: 0.85rem;
  }
  .req {
    padding-block: var(--space-2);
    border-block-start: 1px solid var(--c-primary-50);
  }
  .actions {
    gap: var(--space-2);
  }
  .err {
    color: var(--c-urgent);
  }
</style>
