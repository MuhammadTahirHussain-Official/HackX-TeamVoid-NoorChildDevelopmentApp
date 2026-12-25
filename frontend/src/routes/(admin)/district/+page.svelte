<script lang="ts">
  /** District dashboard: monthly group totals for public-service planners. Never a family, a child or a parent. */
  import { onMount } from 'svelte';
  import { goto } from '$app/navigation';
  import type { SessionOut } from '$lib/api/client';
  import { rest } from '$lib/care.svelte';
  import { CITIES } from '$lib/cities';
  import { isoToday, shortDateTime } from '$lib/dates';
  import { finishedMonths, monthName, topNeeds, type Report } from '$lib/district';
  import { i18n, t } from '$lib/i18n/i18n.svelte';
  import { logout, restoreSession, session, signedIn } from '$lib/stores/session.svelte';
  import Badge from '$components/Badge.svelte';
  import Button from '$components/Button.svelte';
  import LanguageSwitcher from '$components/LanguageSwitcher.svelte';
  import SampleBadge from '$components/SampleBadge.svelte';
  import Shares from '$components/district/Shares.svelte';
  import TopIssues from '$components/district/TopIssues.svelte';
  import Trend from '$components/district/Trend.svelte';

  const TONE = { draft: 'warn', approved: 'success', rejected: 'muted' } as const;
  let phase = $state<'loading' | 'code' | 'open' | 'denied'>('loading');
  let role = $state('');
  let reports = $state<Report[]>([]);
  let city = $state('');
  let month = $state('');
  let code = $state('');
  let setupKey = $state('');
  let error = $state<string | null>(null);
  let busy = $state(false);
  let note = $state('');
  let newCity = $state('LHE');
  const recent = finishedMonths(isoToday(), 6);
  let newMonth = $state(recent[0]!);

  const cities = $derived([...new Set(reports.map((r) => r.city_code))].sort());
  const ofCity = $derived(reports.filter((r) => r.city_code === city));
  const report = $derived(ofCity.find((r) => r.month === month) ?? ofCity[0] ?? null);
  const m = $derived(report?.metrics);
  const history = $derived(
    ofCity
      .filter((r) => report && r.month <= report.month && r.status !== 'rejected')
      .slice(0, 6)
      .reverse()
  );
  const series = (pick: (r: Report) => number | undefined) =>
    history.map((r) => ({ label: monthName(r.month, i18n.locale, 'short'), value: pick(r) ?? null }));
  const topNeed = $derived(topNeeds(m?.needs ?? [], 1)[0]?.key);

  onMount(async () => {
    if (await restoreSession()) await load();
    else await goto('/login?next=/district', { replaceState: true });
  });
  async function leave() {
    await logout();
    await goto('/login?next=/district');
  }
  async function load() {
    const r = await rest<{ role: string; reports: Report[] }>('GET', '/district/reports');
    phase = r.data ? 'open' : r.status === 403 ? 'code' : r.status === 404 ? 'denied' : 'loading';
    if (phase === 'loading') error = r.error;
    if (!r.data) return;
    role = r.data.role;
    reports = r.data.reports;
    city = cities.includes(city) ? city : (reports[0]?.city_code ?? '');
  }
  async function setup() {
    const r = await rest<{ secret: string }>('POST', '/auth/mfa/setup');
    setupKey = r.data?.secret ?? '';
    error = r.error;
  }
  async function verify(e: SubmitEvent) {
    e.preventDefault();
    const r = await rest<SessionOut>('POST', '/auth/mfa/verify', { code: code.trim() });
    error = r.error;
    if (r.data) {
      await signedIn(r.data);
      await load();
    }
  }
  async function change(path: string, body: object) {
    busy = true;
    const r = await rest<Report>('POST', `/district/reports${path}`, body);
    error = r.error;
    if (r.data) {
      note = '';
      await load();
      city = r.data.city_code;
      month = r.data.month;
    }
    busy = false;
  }
</script>

<svelte:head><title>Noor · {t('district.title')}</title></svelte:head>

<div class="board" data-testid="district">
  <header class="bar">
    <div>
      <p class="brand">Noor</p>
      <h1>{t('district.title')}</h1>
    </div>
    <div class="screen-only tools">
      <LanguageSwitcher />
      {#if session.user}
        <button type="button" class="leave" onclick={leave} data-testid="staff-logout">
          {t('auth.logout')}
        </button>
      {/if}
    </div>
  </header>

  <main class="stack">
    {#if error}<p class="panel" role="alert">{error}</p>{/if}
    {#if phase === 'loading'}
      <p aria-busy={!error}>{t('common.loading')}</p>
    {:else if phase === 'denied'}
      <section class="panel stack">
        <p>{t('district.denied')}</p>
        <a href="/today">{t('nav.today')}</a>
      </section>
    {:else if phase === 'code'}
      <form class="panel stack narrow" onsubmit={verify}>
        <label for="totp">{t('admin.code')}</label>
        <input
          id="totp"
          inputmode="numeric"
          autocomplete="one-time-code"
          maxlength="6"
          bind:value={code}
          data-testid="totp"
        />
        <Button type="submit" data-testid="totp-go">{t('admin.verify')}</Button>
        <Button variant="ghost" onclick={setup}>{t('admin.setup')}</Button>
        {#if setupKey}<p>{t('admin.setupKey')} <code>{setupKey}</code></p>{/if}
      </form>
    {:else}
      <div class="filters">
        {#if report}
          <label>
            {t('district.district')}
            <select bind:value={city} data-testid="pick-city">
              {#each cities as c (c)}<option value={c}>{t(`city.${c}`)}</option>{/each}
            </select>
          </label>
          <label>
            {t('district.month')}
            <select
              value={report.month}
              onchange={(e) => (month = e.currentTarget.value)}
              data-testid="pick-month"
            >
              {#each ofCity as r (r.id)}<option value={r.month}>
                  {monthName(r.month, i18n.locale)}
                </option>{/each}
            </select>
          </label>
          <Button variant="ghost" onclick={() => window.print()}>{t('district.print')}</Button>
        {/if}
        <Badge tone="warn">{t('admin.fictional')}</Badge>
        {#if report}<Badge tone={TONE[report.status]}>{t(`district.status.${report.status}`)}</Badge>{/if}
      </div>

      {#if !report || !m}
        <section class="panel"><p>{t('district.empty')}</p></section>
      {:else}
        <h2 class="name" data-testid="report-name">
          {t(`city.${report.city_code}`)} · {monthName(report.month, i18n.locale)}
        </h2>

        <section class="tiles" aria-label={t('district.overview')}>
          <div class="tile">
            <span>{t('district.children')}</span><strong data-testid="kpi-children">{m.children}</strong>
            <small>{t('district.families', { n: m.families })}</small>
          </div>
          <div class="tile">
            <span>{t('district.completed')}</span>
            {#if m.activity.hidden}<em>{t('district.hidden', { n: m.min_group })}</em>
            {:else}
              <strong><bdi>{m.activity.completed_pct}%</bdi></strong>
              <small>{t('district.perWeek', { n: m.activity.per_week ?? 0 })}</small>
            {/if}
          </div>
          <div class="tile">
            <span>{t('district.takingPart')}</span>
            {#if m.activity.taking_part?.pct === undefined}<em>{t('district.hidden', { n: m.min_group })}</em>
            {:else}
              <strong>
                <bdi>{m.activity.taking_part.at_least ? '≥ ' : ''}{m.activity.taking_part.pct}%</bdi>
              </strong>
              <small>{t('district.takingPart.how')}</small>
            {/if}
          </div>
          <div class="tile">
            <span>{t('district.screen')}</span>
            {#if m.screen.hidden}<em>{t('district.hidden', { n: m.min_group })}</em>
            {:else}
              <strong>{t('common.minutes', { n: m.screen.now ?? 0 })}</strong>
              <small>{t('district.screen.start', { n: m.screen.start ?? 0 })}</small>
            {/if}
          </div>
        </section>

        <TopIssues needs={m.needs} />

        <div class="two">
          <section class="panel stack">
            <h2>{t('district.summary')}</h2>
            {#if !report.summary || i18n.locale !== 'en'}
              <p class="lead">
                {t('district.summary.plain', { children: m.children, families: m.families })}
                {#if topNeed}{t('district.summary.need', { need: t(`district.need.${topNeed}`) })}{/if}
              </p>
            {/if}
            {#if report.summary}
              <p class="lead" lang="en" dir="ltr">{report.summary}</p>
              <p class="muted small">{t('district.summary.ai')}</p>
            {/if}
          </section>
          <section class="panel stack">
            <h2>{t('district.steps')}</h2>
            <ol data-testid="steps">
              {#each report.steps as s (s)}<li>{t(`district.step.${s}`)}</li>
              {:else}<li>{t('district.steps.none')}</li>{/each}
            </ol>
            <p class="muted small">{t('district.steps.how')}</p>
            <SampleBadge />
          </section>
        </div>

        <div class="two">
          <section class="panel stack">
            <h2>{t('district.needs')}</h2>
            <p class="muted small">{t('district.needs.how')}</p>
            <Shares cells={m.needs} prefix="district.need" least={m.min_group} />
          </section>
          <div class="stack">
            <section class="panel stack">
              <h2>{t('district.checks')}</h2>
              <Shares cells={m.checks} prefix="district.check" least={m.min_group} />
            </section>
            <section class="panel stack">
              <h2>{t('district.ages')}</h2>
              <Shares cells={m.ages} prefix="district.age" least={m.min_group} inOrder />
            </section>
          </div>
        </div>

        <div class="two">
          <section class="panel stack">
            <h2>{t('district.trend')}</h2>
            {#if history.length > 1}
              <Trend points={series((r) => r.metrics.children)} title={t('district.children')} />
              <Trend
                points={series((r) => r.metrics.activity.completed_pct)}
                title={t('district.completed')}
                unit="%"
              />
            {:else}<p class="muted">{t('district.trend.none')}</p>{/if}
          </section>
          <section class="panel stack">
            <h2>{t('district.services')}</h2>
            <p class="muted small">{t('district.services.how')}</p>
            <table>
              <tbody>
                {#each m.services as s (s.key)}
                  <tr>
                    <th scope="row">{t(`district.service.${s.key}`)}</th>
                    <td>
                      {#if s.n}{s.n}{:else}<Badge tone="warn">{t('district.services.none')}</Badge>{/if}
                    </td>
                  </tr>
                {/each}
              </tbody>
            </table>
            {#if m.activity.joined_in_pct !== undefined}
              <p>{t('district.joinedIn', { n: m.activity.joined_in_pct })}</p>
            {/if}
          </section>
        </div>

        <section class="panel">
          <details>
            <summary>{t('district.table')}</summary>
            <table>
              <thead>
                <tr>
                  <th scope="col">{t('district.month')}</th><th scope="col">{t('district.children')}</th>
                  <th scope="col">{t('district.completed')}</th><th scope="col">{t('district.screen')}</th>
                </tr>
              </thead>
              <tbody>
                {#each history as r (r.id)}
                  <tr>
                    <th scope="row">{monthName(r.month, i18n.locale)}</th>
                    <td>{r.metrics.children}</td>
                    <td>{r.metrics.activity.completed_pct ?? '–'}{r.metrics.activity.hidden ? '' : '%'}</td>
                    <td>{r.metrics.screen.now ?? '–'}</td>
                  </tr>
                {/each}
              </tbody>
            </table>
          </details>
        </section>

        <section class="panel privacy">
          <h2>{t('district.privacy')}</h2>
          <p>{t('district.privacy.body', { n: m.min_group })}</p>
          <p>{t('district.privacy.limits')}</p>
          {#if report.reviewed_at}
            <p class="muted small">
              {t('district.reviewed', { at: shortDateTime(report.reviewed_at, i18n.locale) })}
            </p>
          {/if}
          {#if report.note}<p class="muted small">{t('district.note')}: {report.note}</p>{/if}
        </section>
      {/if}

      {#if role !== 'district_officer'}
        <section class="panel stack screen-only" data-testid="staff-tools">
          <h2>{t('district.staff')}</h2>
          {#if report?.status === 'draft'}
            <p>{t('district.review.how')}</p>
            {#if role === 'clinical_reviewer'}
              <label for="note">{t('district.note')}</label>
              <input id="note" maxlength="300" bind:value={note} />
              <div class="filters">
                {#each ['approved', 'rejected'] as const as d (d)}
                  <Button
                    variant={d === 'approved' ? 'primary' : 'ghost'}
                    disabled={busy}
                    onclick={() => change(`/${report!.id}/review`, { decision: d, note })}
                    data-testid="review-{d}"
                  >
                    {t(`district.review.${d}`)}
                  </Button>
                {/each}
              </div>
            {:else}<p class="muted">{t('district.review.who')}</p>{/if}
          {/if}
          <div class="filters">
            <label>
              {t('district.district')}
              <select bind:value={newCity} data-testid="new-city">
                {#each CITIES as c (c)}<option value={c}>{t(`city.${c}`)}</option>{/each}
              </select>
            </label>
            <label>
              {t('district.month')}
              <select bind:value={newMonth} data-testid="new-month">
                {#each recent as x (x)}<option value={x}>{monthName(x, i18n.locale)}</option>{/each}
              </select>
            </label>
            <Button
              disabled={busy}
              onclick={() => change('', { city_code: newCity, month: newMonth })}
              data-testid="new-report"
            >
              {t(busy ? 'district.making' : 'district.make')}
            </Button>
          </div>
        </section>
      {/if}
    {/if}
  </main>
</div>

<style>
  .tools {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-3);
  }
  .leave {
    min-block-size: var(--touch);
    padding-inline: var(--space-4);
    border: 1px solid #fff;
    border-radius: 999px;
    background: none;
    color: #fff;
    font: inherit;
    font-weight: 600;
    cursor: pointer;
  }
  .board {
    min-block-size: 100vh;
    background: #f4f6fb;
  }
  .bar {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-4);
    align-items: center;
    justify-content: space-between;
    padding: var(--space-4) max(var(--space-4), calc((100% - 1180px) / 2));
    background: #14295c;
    color: #fff;
  }
  .bar h1 {
    margin: 0;
    color: #fff;
    font-size: 1.4rem;
  }
  .brand {
    margin: 0;
    color: #c9d8fb;
    font-size: 0.85rem;
    font-weight: 650;
  }
  main {
    max-inline-size: calc(1180px + 2 * var(--space-4));
    margin-inline: auto;
    padding: var(--space-5) var(--space-4) var(--space-6);
  }
  .panel,
  .tile {
    min-inline-size: 0;
    padding: var(--space-5);
    border: 1px solid var(--c-line);
    border-radius: 12px;
    background: #fff;
  }
  .panel h2 {
    margin: 0;
  }
  .narrow {
    max-inline-size: 420px;
    margin-inline: auto;
  }
  .filters {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-3);
    align-items: end;
  }
  .filters :global(.badge) {
    align-self: center;
  }
  .filters select {
    display: block;
    min-inline-size: 11rem;
  }
  .name {
    margin-block-end: 0;
    font-size: 1.5rem;
  }
  .tiles {
    display: grid;
    gap: var(--space-4);
    grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
  }
  .tile {
    display: grid;
    align-content: start;
    gap: var(--space-1);
  }
  .tile span {
    color: var(--c-muted);
    font-weight: 600;
  }
  .tile strong {
    font-size: 2.1rem;
    line-height: 1.3;
  }
  .tile small,
  .small {
    color: var(--c-muted);
    font-size: 0.85rem;
  }
  .tile em {
    font-style: normal;
  }
  .two {
    display: grid;
    gap: var(--space-4);
    grid-template-columns: repeat(auto-fit, minmax(min(100%, 420px), 1fr));
    align-items: start;
  }
  .lead {
    font-size: 1.05rem;
    margin: 0;
  }
  ol {
    margin: 0;
    padding-inline-start: 1.3rem;
  }
  ol li {
    padding-block: var(--space-1);
  }
  table {
    inline-size: 100%;
    border-collapse: collapse;
  }
  th,
  td {
    padding-block: var(--space-2);
    border-block-end: 1px solid var(--c-line);
    text-align: start;
    font-weight: 500;
    font-variant-numeric: tabular-nums;
  }
  thead th {
    color: var(--c-muted);
    font-size: 0.85rem;
  }
  summary {
    min-block-size: var(--touch);
    align-content: center;
    font-weight: 650;
    cursor: pointer;
  }
  .privacy p {
    margin-block: var(--space-2) 0;
  }
  @media print {
    .screen-only,
    .filters label,
    .filters :global(.btn) {
      display: none;
    }
    .bar {
      color: #000;
      background: none;
    }
    .bar h1,
    .brand {
      color: #000;
    }
    .board {
      background: none;
    }
    .panel,
    .tile {
      break-inside: avoid;
    }
  }
</style>
