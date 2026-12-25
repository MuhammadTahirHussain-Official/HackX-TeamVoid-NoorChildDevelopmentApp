<script lang="ts">
  import { onMount } from 'svelte';
  import { api, asProblem } from '$lib/api/client';
  import { problemMessage } from '$lib/errors';
  import { i18n, t } from '$lib/i18n/i18n.svelte';
  import type { ConsentState } from '$lib/stores/household.svelte';
  import Button from '$components/Button.svelte';
  import Sheet from '$components/Sheet.svelte';
  import SampleBadge from '$components/SampleBadge.svelte';

  let {
    hid,
    submitLabel,
    onsaved
  }: { hid: string; submitLabel?: string; onsaved?: (state: ConsentState[]) => void } = $props();

  let rows = $state<ConsentState[]>([]);
  let choice = $state<Record<string, boolean>>({});
  let error = $state<string | null>(null);
  let busy = $state(false);
  let notice = $state<{ title: string; body: string; review: string } | null>(null);
  let noticeOpen = $state(false);

  /** Sharing with the district has its own question (SharingChoice), so it is never one tick among many. */
  const available = $derived(rows.filter((r) => r.available && r.consent_type !== 'district_insights'));
  const missingRequired = $derived(available.some((r) => r.required && !choice[r.consent_type]));

  onMount(load);

  async function load() {
    const { data } = await api.GET('/api/v1/households/{hid}/consents', { params: { path: { hid } } });
    rows = data ?? [];
    choice = Object.fromEntries(rows.map((r) => [r.consent_type, r.granted ?? false]));
  }

  async function read(docType: string) {
    const locale = i18n.locale;
    const { data } = await api.GET('/api/v1/legal/{doc_type}', {
      params: { path: { doc_type: docType }, query: { locale } }
    });
    if (data) {
      notice = { title: data.title, body: data.body_md, review: data.review_status };
      noticeOpen = true;
    }
  }

  async function submit(e: SubmitEvent) {
    e.preventDefault();
    if (missingRequired) {
      error = t('consent.error.required');
      return;
    }
    busy = true;
    error = null;
    // Withdrawing terms/privacy goes through account deletion, so they are only ever sent as granted.
    const items = available
      .filter(
        (r) =>
          choice[r.consent_type] || (r.granted !== null && !['terms', 'privacy'].includes(r.consent_type))
      )
      .map((r) => ({
        consent_type: r.consent_type as never,
        granted: choice[r.consent_type] ?? false,
        document_version: r.current_version,
        shown_locale: i18n.locale,
        method: 'tap' as const
      }));
    const {
      data,
      error: err,
      response
    } = await api.POST('/api/v1/households/{hid}/consents', {
      params: { path: { hid } },
      body: { items }
    });
    busy = false;
    if (data) {
      rows = data;
      onsaved?.(data);
    } else error = problemMessage(asProblem(err, response.status));
  }
</script>

<form class="stack" onsubmit={submit} data-testid="consent-form">
  {#each available as r (r.consent_type)}
    <div class="consent card-lite">
      <label class="row toggle">
        <input
          type="checkbox"
          bind:checked={choice[r.consent_type]}
          disabled={r.required && r.granted === true && ['terms', 'privacy'].includes(r.consent_type)}
          data-testid="consent-{r.consent_type}"
        />
        <span>
          <strong>{t(`consent.${r.consent_type}.title`)}</strong>
          {#if r.required}<span class="req">{t('consent.required')}</span>{:else}<span class="opt muted">
              {t('consent.optional')}
            </span>{/if}
          <span class="muted block">{t(`consent.${r.consent_type}.summary`)}</span>
        </span>
      </label>
      {#if r.needs_decision && r.decided_version}<p class="muted small">{t('consent.updated')}</p>{/if}
      <button type="button" class="link" onclick={() => read(r.document_type)}>
        {t('consent.readNotice')}
      </button>
    </div>
  {/each}
  {#if error}<p class="err" role="alert">{error}</p>{/if}
  <Button
    type="submit"
    variant="accent"
    block
    disabled={busy || rows.length === 0}
    data-testid="consent-submit"
  >
    {submitLabel ?? t('common.save')}
  </Button>
</form>

<Sheet bind:open={noticeOpen} title={notice?.title ?? ''}>
  {#if notice}
    {#if notice.review === 'sample_unapproved'}<SampleBadge />{/if}
    <p class="notice">{notice.body}</p>
  {/if}
</Sheet>

<style>
  .consent {
    padding: var(--space-3);
    border-radius: var(--radius-md);
    background: var(--c-primary-50);
  }
  .toggle {
    align-items: flex-start;
    flex-wrap: nowrap;
    gap: var(--space-2);
  }
  .toggle input {
    inline-size: 24px;
    block-size: 24px;
    margin-block-start: 4px;
    flex: none;
  }
  .req {
    margin-inline-start: var(--space-1);
    font-size: 0.8rem;
    color: var(--c-primary-700);
  }
  .opt {
    margin-inline-start: var(--space-1);
    font-size: 0.8rem;
  }
  .block {
    display: block;
  }
  .link {
    background: none;
    border: 0;
    color: var(--c-primary);
    text-decoration: underline;
    padding: var(--space-1) 0;
    min-block-size: var(--touch);
    cursor: pointer;
  }
  .small {
    font-size: 0.85rem;
    margin: 0;
  }
  .err {
    color: var(--c-urgent);
    margin: 0;
  }
  .notice {
    white-space: pre-line;
  }
</style>
