<script lang="ts">
  import { onMount } from 'svelte';
  import { page } from '$app/state';
  import {
    dayLabel,
    isoToday,
    loadChild,
    makePlan,
    memberName,
    named,
    rest,
    type Plan,
    type Plans,
    type Proposal,
    type Slot
  } from '$lib/care.svelte';
  import { weekFrom } from '$lib/dates';
  import { t } from '$lib/i18n/i18n.svelte';
  import { household } from '$lib/stores/household.svelte';
  import Badge from '$components/Badge.svelte';
  import Button from '$components/Button.svelte';
  import Card from '$components/Card.svelte';
  import EmptyState from '$components/EmptyState.svelte';
  import SampleBadge from '$components/SampleBadge.svelte';
  import Sheet from '$components/Sheet.svelte';
  import MonthCard from '$components/care/MonthCard.svelte';
  import SlotRow from '$components/care/SlotRow.svelte';

  let plans = $state<Plans | null>(null);
  let childId = $state('');
  let loading = $state(true);
  let making = $state(false);
  let saving = $state(false);
  let error = $state<string | null>(null);
  let missing = $state<string[]>([]);
  let showNew = $state(false);
  let day = $state('');
  let why = $state<Slot | null>(null);
  let whyOpen = $state(false);
  let edit = $state<Slot | null>(null);
  let editOpen = $state(false);
  let moveDay = $state('');
  let moveTime = $state('');
  let skip = $state('no_time');
  let pausing = $state(false);
  let pauseWhy = $state('illness');
  let resumeOn = $state('');

  const guardian = $derived(household.isGuardian);
  const plan = $derived<Plan | null>(
    (showNew ? plans?.proposed : plans?.active) ?? plans?.active ?? plans?.proposed ?? null
  );
  const days = $derived(plan ? weekFrom(plan.week_start) : []);
  /** Today, or the next day with something to do: a plan made in the evening starts tomorrow. */
  const opening = $derived(
    [isoToday(), ...days].find(
      (d) =>
        d >= isoToday() && plan?.slots.some((s) => s.date === d && s.activity_id && s.status !== 'replaced')
    ) ?? isoToday()
  );
  const chosen = $derived(days.includes(day) ? day : days.includes(opening) ? opening : (days[0] ?? ''));
  const slots = $derived((plan?.slots ?? []).filter((s) => s.date === chosen && s.status !== 'replaced'));
  const changed = $derived(
    plans?.active && plans.proposed
      ? plans.proposed.slots.filter(
          (s) =>
            !plans?.active?.slots.some(
              (o) => o.date === s.date && o.start === s.start && o.activity_id === s.activity_id
            )
        ).length
      : 0
  );

  async function load() {
    const child = await loadChild();
    if (child) {
      childId = child.id;
      const r = await rest<Plans>('GET', `/children/${child.id}/plans/current`);
      plans = r.data ?? plans;
      error = r.error;
      if (plans?.run?.status === 'queued' || plans?.run?.status === 'running') await make();
    }
    loading = false;
  }
  onMount(() => {
    showNew = page.url.searchParams.has('new');
    void load().then(() => {
      // Straight from the family's questions: make the first plan without another tap.
      if (page.url.searchParams.has('make') && guardian && childId && !plan) void make();
    });
  });

  async function make(light?: boolean) {
    if (making) return;
    making = true;
    missing = [];
    const r = await makePlan(childId, light);
    making = false;
    error = r.error;
    if (r.data?.status === 'failed') {
      missing = r.data.missing;
      error = t(
        missing.length ? 'plan.missing' : r.data.error_code === 'week_over' ? 'plan.weekOver' : 'plan.failed'
      );
    }
    const p = await rest<Plans>('GET', `/children/${childId}/plans/current`);
    plans = p.data ?? plans;
    showNew = Boolean(plans?.proposed);
  }
  async function saveSheet() {
    saving = true;
    const { saveWeekSheet } = await import('$lib/week-sheet'); // only loaded when somebody wants the file
    error = await saveWeekSheet(plan!);
    saving = false;
  }
  /** Run one change, then show the newest state. */
  async function act(call: ReturnType<typeof rest>, then?: () => void) {
    const r = await call;
    error =
      r.status === 422 && r.problem?.reasons
        ? t('plan.edit.noFit')
        : r.status === 412
          ? t('plan.edit.conflict')
          : r.error;
    if (!r.error) then?.();
    if (!r.error || r.status === 412 || r.status === 409) await load();
  }
  const accept = () => act(rest('POST', `/plans/${plan!.id}/accept`), () => (showNew = false));
  const decide = (p: Proposal, yes: boolean) =>
    act(rest('POST', `/proposals/${p.id}/decision`, { accept: yes }));
  const suggestion = (id: string, yes: boolean) =>
    act(rest('POST', `/shortfall-suggestions/${id}/decision`, { accept: yes }));
  const pause = (reason: string | null) =>
    act(
      rest(
        'POST',
        `/plans/${plan!.id}/pause`,
        reason ? { reason, ...(resumeOn ? { resume_on: resumeOn } : {}) } : {}
      ),
      () => (pausing = false)
    );
  const change = (body: object) =>
    act(
      rest('PATCH', `/plan-slots/${edit!.id}`, body, { 'If-Match': `"${edit!.version}"` }),
      () => (editOpen = false)
    );
  function openEdit(s: Slot) {
    edit = s;
    moveDay = s.date;
    moveTime = s.start;
    error = null;
    editOpen = true;
  }
  const reason = (r: { code: string; domain?: string; interest?: string }) =>
    t(`reason.${r.code}`, {
      domain: r.domain ? t(`domain.${r.domain}`) : '',
      interest: r.interest ? t(`interest.${r.interest}`) : ''
    });
</script>

<div class="page stack" data-testid="plan">
  <div class="row between">
    <h1>{t('plan.title')}</h1>
    {#if plan}<SampleBadge />{/if}
  </div>
  {#if error}<p role="alert">{error}</p>{/if}
  {#if missing.length}
    <div class="row">
      {#if missing.includes('routine')}<Button href="/routines">{t('plan.fix.routine')}</Button>{/if}
      {#if missing.some((m) => m !== 'routine')}<Button href="/child/intake">
          {t('plan.fix.intake')}
        </Button>{/if}
    </div>
  {/if}
  {#if making}
    <Card><p aria-busy="true" role="status" data-testid="making">{t('plan.making')}</p></Card>
  {/if}
  {#if loading}
    <p class="muted" aria-busy="true">{t('common.loading')}</p>
  {:else if !childId}
    <EmptyState title={t('today.noChild')} />
  {:else if !plan}
    <EmptyState title={t('today.noPlan')}>
      {#if guardian}
        <p>{t('plan.about')}</p>
        <Button disabled={making} onclick={() => make()} data-testid="make-plan">{t('plan.make')}</Button>
      {/if}
    </EmptyState>
  {:else}
    {#if plans?.month}
      <MonthCard
        month={plans.month}
        ondone={async (goOn) => {
          await load();
          showNew = goOn && Boolean(plans?.proposed);
        }}
      />
    {/if}
    {#each plans?.proposals ?? [] as p (p.id)}
      <Card>
        <p>
          {t(`proposal.${p.rule_code}`, {
            title: named(p.title ?? ''),
            n: Number(p.payload.reduce_pct ?? 0)
          })}
          {#if p.private}<Badge tone="muted">{t('plan.onlyYou')}</Badge>{/if}
        </p>
        <div class="row">
          <Button onclick={() => decide(p, true)} data-testid="proposal-yes">{t('plan.yes')}</Button>
          <Button variant="ghost" onclick={() => decide(p, false)}>{t('plan.notNow')}</Button>
        </div>
      </Card>
    {/each}
    {#if plans?.active && plans.proposed}
      <div class="row" role="tablist">
        <button
          type="button"
          class="tab"
          role="tab"
          aria-selected={!showNew}
          onclick={() => (showNew = false)}
        >
          {t('plan.current')}
        </button>
        <button type="button" class="tab" role="tab" aria-selected={showNew} onclick={() => (showNew = true)}>
          {t('plan.new', { n: changed })}
        </button>
      </div>
    {/if}
    {#if plan.status === 'proposed'}
      <Card>
        <p>{t('plan.review')}</p>
        {#if guardian}<Button onclick={accept} data-testid="accept-plan">{t('plan.accept')}</Button>{/if}
      </Card>
    {/if}
    {#if plan.paused}
      <Card>
        <p>{t('today.paused')}</p>
        {#if guardian}<Button onclick={() => pause(null)}>{t('plan.resume')}</Button>{/if}
      </Card>
    {/if}
    {#if plan.carried_forward}<p class="muted">{t('plan.carried')}</p>{/if}
    {#if plan.mode === 'light'}<p><Badge tone="info">{t('plan.lightNow')}</Badge></p>{/if}
    {#each plan.suggestions as s (s.id)}
      <Card>
        <p>
          {t(`suggestion.${s.code}`, { start: s.start, end: s.end, n: s.gain_sessions })}
          <Badge tone="muted">{t('plan.onlyYou')}</Badge>
        </p>
        <div class="row">
          <Button onclick={() => suggestion(s.id, true)}>{t('plan.yes')}</Button>
          <Button variant="ghost" onclick={() => suggestion(s.id, false)}>{t('plan.notNow')}</Button>
        </div>
      </Card>
    {/each}

    <div class="days" role="tablist" aria-label={t('plan.title')}>
      {#each days as d (d)}
        <button
          type="button"
          class="tab"
          role="tab"
          aria-selected={chosen === d}
          onclick={() => (day = d)}
          {@attach (el) => {
            if (chosen === d)
              el.parentElement?.scrollTo({ left: el.offsetLeft - el.parentElement.offsetWidth / 2 });
          }}
        >
          {dayLabel(d)}
        </button>
      {/each}
    </div>
    {#each slots as s (s.id)}
      <SlotRow slot={s}>
        {#if s.full && s.reasons?.length}
          <button type="button" class="quiet-action" onclick={() => ((why = s), (whyOpen = true))}>
            {t('plan.why')}
          </button>
        {/if}
        {#if s.full && s.status === 'planned' && s.date >= isoToday() && (guardian || s.mine)}
          <button type="button" class="quiet-action" onclick={() => openEdit(s)} data-testid="slot-edit">
            {t('plan.change')}
          </button>
        {/if}
      </SlotRow>
    {:else}<EmptyState title={t('today.free')} />{/each}

    <Card>
      <h2>{t('plan.share')}</h2>
      {#each Object.entries(plan.minutes_by_member) as [id, m] (id)}
        <p>{memberName(id)}: {t('plan.minutes', { solo: m.solo ?? 0, joint: m.joint ?? 0 })}</p>
      {/each}
      <div class="row">
        <Button disabled={saving} onclick={saveSheet} data-testid="save-sheet">
          {t(saving ? 'common.loading' : 'plan.print')}
        </Button>
        {#if guardian}
          <Button variant="ghost" disabled={making} onclick={() => make(plan?.mode === 'light')}>
            {t('plan.again')}
          </Button>
          <Button variant="ghost" disabled={making} onclick={() => make(plan?.mode !== 'light')}>
            {t(plan.mode === 'light' ? 'plan.normal' : 'plan.light')}
          </Button>
          {#if plan.status === 'active' && !plan.paused}<Button
              variant="ghost"
              onclick={() => (pausing = true)}
            >
              {t('plan.pause')}
            </Button>{/if}
        {/if}
      </div>
    </Card>
  {/if}
</div>

<Sheet bind:open={whyOpen} title={t('plan.why')}>
  <ul>
    {#each why?.reasons ?? [] as r (r.code)}<li>{reason(r)}</li>{/each}
  </ul>
</Sheet>

<Sheet bind:open={editOpen} title={t('plan.change')}>
  {#if edit}
    <div class="stack">
      {#if error}<p role="alert">{error}</p>{/if}
      {#if edit.activity_id}
        {#if edit.alternatives?.length}
          <h3>{t('plan.edit.swap')}</h3>
          {#each edit.alternatives as alt (alt.id)}
            <Button
              variant="ghost"
              block
              onclick={() => change({ action: 'swap', activity_id: alt.id })}
              data-testid="swap"
            >
              {named(alt.title)}
            </Button>
          {/each}
        {/if}
        <h3>{t('plan.edit.move')}</h3>
        <div class="row">
          <select aria-label={t('plan.edit.day')} bind:value={moveDay}>
            {#each days.filter((d) => d >= isoToday()) as d (d)}<option value={d}>
                {dayLabel(d)}
              </option>{/each}
          </select>
          <input type="time" step="900" aria-label={t('plan.edit.time')} bind:value={moveTime} />
          <Button onclick={() => change({ action: 'move', date: moveDay, start: moveTime })}>
            {t('common.save')}
          </Button>
        </div>
      {/if}
      <h3>{t('plan.edit.skip')}</h3>
      <p class="muted">{t('feedback.noShame')}</p>
      <div class="row">
        <select aria-label={t('card.why')} bind:value={skip}>
          {#each ['no_time', 'child_unwell', 'child_not_in_mood', 'guests', 'i_was_tired', 'other'] as s (s)}<option
              value={s}
            >
              {t(`skip.${s}`)}
            </option>{/each}
        </select>
        <Button
          variant="ghost"
          onclick={() => change({ action: 'skip', skip_reason: skip })}
          data-testid="skip"
        >
          {t('plan.edit.skip')}
        </Button>
      </div>
    </div>
  {/if}
</Sheet>

<Sheet bind:open={pausing} title={t('plan.pause')}>
  <div class="stack">
    <p>{t('plan.pauseText')}</p>
    <select aria-label={t('card.why')} bind:value={pauseWhy}>
      {#each ['illness', 'travel', 'family_event', 'break', 'other'] as p (p)}<option value={p}>
          {t(`pause.${p}`)}
        </option>{/each}
    </select>
    <label for="resume">{t('plan.resumeOn')}</label>
    <input id="resume" type="date" min={isoToday()} bind:value={resumeOn} />
    <Button onclick={() => pause(pauseWhy)}>{t('plan.pause')}</Button>
  </div>
</Sheet>

<style>
  .between {
    justify-content: space-between;
  }
  .days {
    position: relative;
    display: flex;
    gap: var(--space-2);
    overflow-x: auto;
    padding-block-end: var(--space-1);
  }
  .tab {
    flex: none;
    min-block-size: var(--touch);
    padding-inline: var(--space-3);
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
</style>
