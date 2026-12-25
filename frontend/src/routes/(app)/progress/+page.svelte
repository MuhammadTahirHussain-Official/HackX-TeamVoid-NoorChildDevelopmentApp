<script lang="ts">
  /** Practice facts only: no scores, no streaks, no comparison (§14.2, D-18). */
  import { onMount } from 'svelte';
  import { loadChild, memberName, openPrintable, rest } from '$lib/care.svelte';
  import { i18n, t } from '$lib/i18n/i18n.svelte';
  import { household } from '$lib/stores/household.svelte';
  import Button from '$components/Button.svelte';
  import Card from '$components/Card.svelte';
  import EmptyState from '$components/EmptyState.svelte';
  import Bars from '$components/care/Bars.svelte';

  interface Week {
    week_start: string;
    planned: number;
    done: number;
    good: number;
    moments: number;
    minutes: number;
    paused: boolean;
    screen: number | null;
  }
  interface Progress {
    weeks: Week[];
    domains: Record<string, number>;
    minutes_by_member: Record<string, number>;
    observed: Record<string, number>;
    programme_week: number;
    stage: string;
    total_moments: number;
    days_practised: number;
    screen_goal: { target: number; last: number | null; baseline: number } | null;
  }
  const STAGES = ['discover', 'connect', 'communicate', 'grow'];
  const TABS = ['journey', 'skills', 'achievements'] as const;

  let data = $state<Progress | null>(null);
  let childId = $state('');
  let tab = $state<(typeof TABS)[number]>('journey');
  let loading = $state(true);
  let error = $state<string | null>(null);

  onMount(async () => {
    const child = await loadChild();
    if (child) {
      childId = child.id;
      const r = await rest<Progress>('GET', `/children/${child.id}/progress`);
      data = r.data;
      error = r.error;
    }
    loading = false;
  });
  const short = (iso: string) => `${Number(iso.slice(8))}/${Number(iso.slice(5, 7))}`;
  const most = $derived(Math.max(1, ...Object.values(data?.domains ?? {})));
  const wins = $derived(
    data
      ? [
          { key: 'win.first', on: data.total_moments >= 1 },
          { key: 'win.ten', on: data.total_moments >= 10 },
          { key: 'win.days', on: data.days_practised >= 7 },
          { key: 'win.domains', on: Object.keys(data.domains).length >= 4 },
          { key: 'win.word', on: (data.observed.new_word ?? 0) > 0 },
          { key: 'win.together', on: Object.keys(data.minutes_by_member).length >= 2 }
        ]
      : []
  );
</script>

<div class="page stack" data-testid="progress">
  <h1>{t('nav.progress')}</h1>
  {#if error}<p role="alert">{error}</p>{/if}
  {#if loading}
    <p aria-busy="true">{t('common.loading')}</p>
  {:else if !data}
    <EmptyState title={t('today.noChild')} />
  {:else}
    <div class="row" role="tablist">
      {#each TABS as x (x)}
        <button type="button" class="tab" role="tab" aria-selected={tab === x} onclick={() => (tab = x)}>
          {t(`progress.tab.${x}`)}
        </button>
      {/each}
    </div>
    {#if tab === 'journey'}
      <Card>
        <ol class="path">
          {#each STAGES as s (s)}
            <li aria-current={s === data.stage ? 'step' : undefined}><span></span>{t(`stage.${s}`)}</li>
          {/each}
        </ol>
        <p>{t(`stage.${data.stage}.text`)}</p>
        <p class="muted">{t('progress.practice')}</p>
      </Card>
      <Card>
        <h2>{t('progress.sessions')}</h2>
        <Bars
          label={t('progress.sessions')}
          rows={data.weeks.map((w) => ({
            label: short(w.week_start),
            value: w.done,
            of: Math.max(w.planned, w.done),
            note: w.paused ? t('progress.paused') : ''
          }))}
        />
        <p class="muted">{t('progress.sessionsNote')}</p>
      </Card>
      <Card>
        <h2>{t('progress.engaged')}</h2>
        <Bars
          colour="var(--c-success)"
          label={t('progress.engaged')}
          rows={data.weeks.map((w) => ({ label: short(w.week_start), value: w.good }))}
        />
      </Card>
      {#if data.weeks.some((w) => w.screen !== null) || data.screen_goal}
        <Card>
          <h2>{t('progress.screen')}</h2>
          <Bars
            colour="var(--d-play)"
            label={t('progress.screen')}
            rows={data.weeks.map((w) => ({ label: short(w.week_start), value: w.screen }))}
          />
          {#if data.screen_goal}<p>{t('today.screen', { n: data.screen_goal.target })}</p>{/if}
          <p class="muted">{t('progress.screenNote')}</p>
        </Card>
      {/if}
    {:else if tab === 'skills'}
      <Card>
        <h2>{t('progress.tab.skills')}</h2>
        {#each Object.entries(data.domains) as [d, n] (d)}
          <p class="line">
            <span>{t(`domain.${d}`)}</span><span class="bar" style:inline-size="{(n / most) * 50}%"></span><b>
              {n}
            </b>
          </p>
        {:else}<EmptyState title={t('progress.empty')} />{/each}
      </Card>
      {#if Object.keys(data.observed).length}
        <Card>
          <h2>{t('progress.observed')}</h2>
          <ul>
            {#each Object.entries(data.observed) as [tag, n] (tag)}<li>{t(`tag.${tag}`)}: {n}</li>{/each}
          </ul>
        </Card>
      {/if}
      <Card>
        <h2>{t('progress.together')}</h2>
        {#each Object.entries(data.minutes_by_member) as [id, n] (id)}
          <p>{memberName(id)}: {t('common.minutes', { n })}</p>
        {:else}<p class="muted">{t('progress.empty')}</p>{/each}
      </Card>
    {:else}
      <Card>
        <ul class="wins">
          {#each wins as w (w.key)}<li class:on={w.on}>
              <span aria-hidden="true">{w.on ? '🌟' : '○'}</span>
              {t(w.key)}
            </li>{/each}
        </ul>
        <p class="muted">{t('progress.gentle')}</p>
      </Card>
    {/if}
    {#if household.isGuardian}
      <Card>
        <h2>{t('progress.report')}</h2>
        <p>{t('progress.reportText')}</p>
        <div class="row">
          <Button
            onclick={async () =>
              (error = await openPrintable(`/children/${childId}/doctor-report?locale=${i18n.locale}`))}
            data-testid="doctor-report"
          >
            {t('progress.reportOpen')}
          </Button>
          <Button variant="ghost" href="/checkin?kind=weekly">{t('checkin.weekly')}</Button>
          <Button variant="ghost" href="/checkin">{t('checkin.title')}</Button>
        </div>
      </Card>
    {/if}
  {/if}
</div>

<style>
  .tab {
    min-block-size: var(--touch);
    padding-inline: var(--space-4);
    border-radius: 999px;
    border: 1px solid #c5d3ef;
    background: #fff;
    color: var(--c-text);
    cursor: pointer;
  }
  .tab[aria-selected='true'] {
    background: var(--c-primary);
    color: #fff;
  }
  .path {
    list-style: none;
    display: grid;
    grid-template-columns: repeat(4, 1fr);
    padding: 0;
    text-align: center;
    font-size: 0.85rem;
  }
  .path span {
    display: block;
    inline-size: 26px;
    block-size: 26px;
    margin: 0 auto var(--space-1);
    border-radius: 50%;
    background: #c5d3ef;
  }
  .path [aria-current] {
    font-weight: 800;
  }
  .path [aria-current] span {
    background: var(--c-accent);
    outline: 4px solid #fdf0c8;
  }
  .line {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    margin-block: var(--space-2);
  }
  .line span:first-child {
    inline-size: 35%;
  }
  .bar {
    block-size: 14px;
    border-radius: 7px;
    background: var(--c-primary);
  }
  .wins {
    list-style: none;
    padding: 0;
    display: grid;
    gap: var(--space-3);
    color: var(--c-muted);
  }
  .wins .on {
    color: var(--c-text);
    font-weight: 700;
  }
</style>
