<script lang="ts">
  /** A guardian's free choice about anonymous district totals. Nothing is preselected and both answers look the same. */
  import { onMount } from 'svelte';
  import { rest } from '$lib/care.svelte';
  import { CITIES } from '$lib/cities';
  import { i18n, t } from '$lib/i18n/i18n.svelte';
  import { household, loadHousehold, type ConsentState } from '$lib/stores/household.svelte';
  import SampleBadge from '$components/SampleBadge.svelte';
  import Sheet from '$components/Sheet.svelte';

  let { hid, onsaved }: { hid: string; onsaved?: () => void } = $props();
  let row = $state<ConsentState | null>(null);
  let city = $state(household.current?.city_code ?? '');
  let error = $state<string | null>(null);
  let busy = $state(false);
  let notice = $state<{ title: string; body_md: string } | null>(null);
  let open = $state(false);
  const cities = $derived(
    CITIES.map((c) => ({ c, name: t(`city.${c}`) })).sort((a, b) => a.name.localeCompare(b.name, i18n.locale))
  );
  const pick = (rows: ConsentState[] | null) =>
    rows?.find((r) => r.consent_type === 'district_insights') ?? null;

  onMount(async () => {
    const r = await rest<ConsentState[]>('GET', `/households/${hid}/consents`);
    row = pick(r.data);
    error = r.error;
  });
  async function read() {
    notice = (
      await rest<{ title: string; body_md: string }>('GET', `/legal/district_notice?locale=${i18n.locale}`)
    ).data;
    open = notice !== null;
  }
  async function choose(granted: boolean) {
    if (!row) return;
    if (granted && !city) {
      error = t('sharing.pickCity');
      return;
    }
    busy = true;
    error = null;
    if (granted && city !== household.current?.city_code) {
      const r = await rest('PATCH', `/households/${hid}`, { city_code: city });
      error = r.error;
      if (!error) await loadHousehold();
    }
    if (!error) {
      const item = {
        consent_type: row.consent_type,
        granted,
        document_version: row.current_version,
        shown_locale: i18n.locale,
        method: 'tap'
      };
      const r = await rest<ConsentState[]>('POST', `/households/${hid}/consents`, { items: [item] });
      error = r.error;
      row = pick(r.data) ?? row;
    }
    busy = false;
    if (!error) onsaved?.();
  }
</script>

<div class="stack" data-testid="sharing">
  <h2>{t('sharing.title')}</h2>
  <p>{t('sharing.body')}</p>
  <ul>
    <li>{t('sharing.what')}</li>
    <li>{t('sharing.never')}</li>
    <li>{t('sharing.free')}</li>
  </ul>
  <p class="muted">{t('sharing.today')}</p>
  <button type="button" class="quiet-action" onclick={read}>{t('consent.readNotice')}</button>
  <label for="district">{t('sharing.city')}</label>
  <select id="district" bind:value={city} data-testid="sharing-city">
    <option value="">{t('sharing.choose')}</option>
    {#each cities as { c, name } (c)}<option value={c}>{name}</option>{/each}
  </select>
  {#if error}<p class="err" role="alert">{error}</p>{/if}
  <div class="pair">
    {#each [true, false] as yes (yes)}
      <button
        type="button"
        disabled={busy || !row}
        aria-pressed={row?.granted === yes}
        onclick={() => choose(yes)}
        data-testid={yes ? 'sharing-yes' : 'sharing-no'}
      >
        {t(yes ? 'sharing.yes' : 'sharing.no')}
      </button>
    {/each}
  </div>
</div>

<Sheet bind:open title={notice?.title ?? ''}>
  <SampleBadge />
  <p class="notice">{notice?.body_md}</p>
</Sheet>

<style>
  ul {
    padding-inline-start: 1.2rem;
  }
  select {
    inline-size: 100%;
    margin-block-start: 0;
  }
  .pair {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: var(--space-3);
  }
  .pair button {
    min-block-size: 52px;
    border: 2px solid var(--c-primary);
    border-radius: 999px;
    background: #fff;
    color: var(--c-primary-700);
    font-weight: 650;
    cursor: pointer;
  }
  .pair [aria-pressed='true'] {
    background: var(--c-primary-50);
    box-shadow: inset 0 0 0 1px var(--c-primary);
  }
  .err {
    color: var(--c-urgent);
  }
  .notice {
    white-space: pre-line;
  }
</style>
