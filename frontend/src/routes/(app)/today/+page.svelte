<script lang="ts">
  import { onMount } from 'svelte';
  import { goto } from '$app/navigation';
  import {
    care,
    dayLabel,
    loadToday,
    memberName,
    named,
    rest,
    syncOutbox,
    type Slot
  } from '$lib/care.svelte';
  import { simpleView } from '$lib/simple';
  import { t } from '$lib/i18n/i18n.svelte';
  import { household } from '$lib/stores/household.svelte';
  import { session } from '$lib/stores/session.svelte';
  import Avatar from '$components/Avatar.svelte';
  import Badge from '$components/Badge.svelte';
  import Button from '$components/Button.svelte';
  import Icon from '$components/Icon.svelte';
  import Card from '$components/Card.svelte';
  import EmptyState from '$components/EmptyState.svelte';
  import ProgressBar from '$components/ProgressBar.svelte';
  import SampleBadge from '$components/SampleBadge.svelte';
  import DaySheet from '$components/care/DaySheet.svelte';
  import FeedbackSheet from '$components/care/FeedbackSheet.svelte';
  import MonthCard from '$components/care/MonthCard.svelte';
  import ReferralCard from '$components/care/ReferralCard.svelte';
  import SlotRow from '$components/care/SlotRow.svelte';
  import StuckSheet from '$components/care/StuckSheet.svelte';

  let loading = $state(true);
  let error = $state<string | null>(null);
  let due = $state<'milestones' | 'weekly' | null>(null);
  let day = $state(0);
  let stuck = $state(false);
  let changing = $state(false);
  let feedback = $state(false);
  let slot = $state<Slot | null>(null);
  let unread = $state(0);

  const pack = $derived(care.today);
  const now = $derived(pack?.days[day]);
  const done = $derived((now?.slots ?? []).filter((s) => s.status !== 'planned').length);
  /** One clear next step (the first thing still open today), then everything else. */
  const next = $derived(
    day === 0 && !pack?.paused
      ? (now?.slots ?? []).find((s) => s.status === 'planned' && s.activity_id && s.full)
      : undefined
  );
  const groups = $derived([
    {
      key: 'today.solo',
      slots: (now?.slots ?? []).filter((s) => s !== next && s.activity_id && s.members.length === 1)
    },
    {
      key: 'today.joint',
      slots: (now?.slots ?? []).filter((s) => s !== next && s.activity_id && s.members.length > 1)
    },
    { key: 'today.moments', slots: (now?.slots ?? []).filter((s) => !s.activity_id) }
  ]);

  async function load() {
    error = await loadToday();
    loading = false;
    unread = (await rest<{ unread: number }>('GET', '/me/notifications')).data?.unread ?? 0;
    if (household.isGuardian && care.child && !care.stale) {
      const r = await rest<{ milestones_due: boolean; weekly_due: boolean }>(
        'GET',
        `/children/${care.child.id}/checkins/due`
      );
      due = r.data?.weekly_due ? 'weekly' : r.data?.milestones_due ? 'milestones' : null;
    }
  }
  onMount(() => {
    void load();
    const again = () => void syncOutbox().then(load);
    window.addEventListener('online', again);
    return () => window.removeEventListener('online', again);
  });
  function tell(s: Slot) {
    slot = s;
    feedback = true;
  }
</script>

<div class="page stack" data-testid="today">
  <header class="top">
    <h1>{t('today.hello', { name: session.user?.display_name ?? '' })}</h1>
    <a class="bell" href="/inbox" aria-label="{t('inbox.title')}{unread ? ` (${unread})` : ''}">
      <Icon name="bell" />{#if unread}<span class="dot" aria-hidden="true">{unread}</span>{/if}
    </a>
  </header>
  {#if care.stale}<p><Badge tone="warn">{t('today.offlineCopy')}</Badge></p>{/if}
  {#if care.waiting}<p role="status">
      <Badge tone="info">{t('today.waiting', { n: care.waiting })}</Badge>
    </p>{/if}
  {#if error}<p role="alert">{error}</p>
    <Button onclick={load}>{t('common.retry')}</Button>{/if}
  {#if loading}
    <p class="muted" aria-busy="true">{t('common.loading')}</p>
  {:else if !pack}
    <EmptyState title={t('today.noChild')}>
      {#if household.isGuardian}<Button href="/child">{t('nav.child')}</Button>{/if}
    </EmptyState>
  {:else}
    {#each pack.cards as card (card.event_id)}<ReferralCard {card} onchange={load} />{/each}
    {#if pack.month && !care.stale}
      <MonthCard month={pack.month} ondone={(goOn) => (goOn ? goto('/plan?new') : load())} />
    {/if}
    <div class="row child">
      <Avatar name={pack.child.nickname} avatar={pack.child.avatar} size={56} />
      <div class="grow">
        <strong>{pack.child.nickname}</strong>
        {#if now?.slots.length}
          <ProgressBar value={done} max={now.slots.length} />
          <p class="muted small">{t('today.done', { done, total: now.slots.length })}</p>
        {/if}
      </div>
    </div>
    <div class="row tabs" role="tablist">
      {#each pack.days as d, i (d.date)}
        <button type="button" class="tab" role="tab" aria-selected={day === i} onclick={() => (day = i)}>
          {i === 0 ? t('nav.today') : t('today.tomorrow')} · {dayLabel(d.date)}
        </button>
      {/each}
    </div>
    {#if pack.paused}
      <Card>
        <p>{t('today.paused')}</p>
        <Button href="/plan" variant="ghost">{t('nav.plan')}</Button>
      </Card>
    {:else if !pack.has_plan}
      <EmptyState title={t('today.noPlan')}>
        {#if household.isGuardian}<Button href="/plan" data-testid="go-plan">{t('plan.make')}</Button>{/if}
      </EmptyState>
    {:else if !now?.slots.length}
      <EmptyState title={t('today.free')} />
    {/if}
    {#if next}
      <section class="next" aria-label={t('today.next')} data-testid="slot" data-status={next.status}>
        <p class="kicker">{t('today.next')} · <bdi>{next.start}</bdi></p>
        <h2>{named(next.title)}</h2>
        <p class="meta">
          {#if next.minutes}{t('common.minutes', { n: next.minutes })} ·{/if}
          {next.members.length > 1 ? t('plan.together') : memberName(next.members[0] ?? '')}
        </p>
        <div class="go">
          <Button
            variant="accent"
            block
            href="/activity/{next.activity_id}?slot={next.id}"
            data-testid="slot-start"
          >
            <Icon name="play" />{t('common.start')}
          </Button>
          <button type="button" class="told" onclick={() => tell(next)} data-testid="slot-tell">
            {t('today.tell')}
          </button>
        </div>
      </section>
    {:else if day === 0 && pack.has_plan && !pack.paused && now?.slots.length && done > 0}
      <p class="finished">{t('today.allDone')}</p>
    {/if}
    <!-- Always there while a plan runs: the box itself says when nothing is left to change. -->
    {#if pack.has_plan && !pack.paused}
      <Button variant="ghost" block onclick={() => (changing = true)} data-testid="day-open">
        {t('adjust.open')}
      </Button>
    {/if}
    {#if due}
      <Card>
        <div class="row due">
          <p class="grow">{t(`today.due.${due}`)}</p>
          <Button
            variant="ghost"
            href="/checkin{due === 'weekly' ? '?kind=weekly' : ''}"
            data-testid="checkin-start"
          >
            {t('checkin.start')}
          </Button>
        </div>
      </Card>
    {/if}
    {#if !pack.paused}
      {#each groups as g (g.key)}
        {#if g.slots.length}
          <section class="stack" aria-label={t(g.key)}>
            <h2>{t(g.key)}</h2>
            {#each g.slots as s (s.id)}
              <SlotRow slot={s}>
                {#if s.status === 'planned' && s.activity_id}
                  <Button
                    variant="ghost"
                    href="/activity/{s.activity_id}?slot={s.id}"
                    data-testid="slot-start"
                  >
                    {t('common.start')}
                  </Button>
                {/if}
                {#if s.status === 'planned' && s.activity_id && day === 0}
                  <button type="button" class="told" onclick={() => tell(s)} data-testid="slot-tell">
                    {t('today.tell')}
                  </button>
                {/if}
              </SlotRow>
            {/each}
          </section>
        {/if}
      {/each}
    {/if}
    <Button variant="ghost" block onclick={() => (stuck = true)}>{t('stuck.title')}</Button>
    {#if pack.screen}<p class="muted small centre">{t('today.screen', { n: pack.screen.target })}</p>{/if}
    <p class="row quiet">
      <a href="/resources">{t('nav.resources')}</a> ·
      <a href="/simple" onclick={() => simpleView(true)}>{t('simple.title')}</a>
      ·
      <a href="/urgent-signs">{t('safety.urgent.title')}</a>
    </p>
    <SampleBadge />
  {/if}
</div>
<StuckSheet bind:open={stuck} />
{#if pack}<DaySheet bind:open={changing} childId={pack.child.id} onchange={load} />{/if}
{#if slot?.activity_id}
  <FeedbackSheet
    bind:open={feedback}
    activityId={slot.activity_id}
    slotId={slot.id}
    date={slot.date}
    success={named(slot.success)}
  />
{/if}

<style>
  .top {
    display: flex;
    align-items: center;
    gap: var(--space-2);
  }
  .top h1 {
    flex: 1;
    margin: 0;
  }
  .bell {
    position: relative;
    display: grid;
    place-items: center;
    inline-size: var(--touch);
    block-size: var(--touch);
    border-radius: 50%;
    background: var(--c-primary-50);
  }
  .dot {
    position: absolute;
    inset-block-start: 0;
    inset-inline-end: 0;
    min-inline-size: 18px;
    padding-inline: 4px;
    border-radius: 999px;
    background: var(--c-accent);
    color: var(--c-text);
    font-size: 0.7rem;
    font-weight: 700;
    line-height: 18px;
    text-align: center;
  }
  .grow {
    flex: 1;
    min-inline-size: 0;
  }
  .grow p,
  p.grow {
    margin: 0;
  }
  .due,
  .child {
    flex-wrap: nowrap;
    gap: var(--space-3);
  }
  .small {
    font-size: 0.85rem;
  }
  .next {
    padding: var(--space-5);
    border-radius: 24px;
    background: linear-gradient(150deg, #2460d6, #163f94);
    color: #fff;
    box-shadow: 0 12px 28px rgba(22, 63, 148, 0.22);
  }
  .next h2 {
    color: #fff;
    font-size: 1.5rem;
    margin-block: var(--space-1);
  }
  .next p {
    margin: 0;
  }
  .kicker {
    font-weight: 650;
  }
  .go {
    display: grid;
    gap: var(--space-1);
    margin-block-start: var(--space-4);
  }
  .told {
    min-block-size: var(--touch);
    padding-inline: var(--space-3);
    border: 0;
    background: none;
    color: var(--c-primary);
    font-weight: 600;
    cursor: pointer;
  }
  .next .told {
    color: #fff;
  }
  .finished {
    margin-block: var(--space-4);
    text-align: center;
    font-weight: 650;
  }
  .centre {
    text-align: center;
  }
  .quiet {
    justify-content: center;
    font-size: 0.9rem;
  }
  .tab {
    flex: 1;
    min-block-size: var(--touch);
    border-radius: 12px;
    border: 0;
    background: none;
    color: var(--c-muted);
    font-weight: 600;
    cursor: pointer;
  }
  .tab[aria-selected='true'] {
    background: #fff;
    color: var(--c-text);
    box-shadow: 0 1px 4px rgba(27, 37, 64, 0.14);
  }
  .tabs {
    flex-wrap: nowrap;
    padding: 4px;
    border-radius: 16px;
    background: #e9eef8;
  }
</style>
