<script lang="ts">
  /** Developmental and weekly check-in, and the three questions (§8.6, §8.8). No score is ever shown. */
  import { onMount } from 'svelte';
  import { page } from '$app/state';
  import { library, loadChild, named, rest, type Activity, type CareCard } from '$lib/care.svelte';
  import { i18n, t, type Locale } from '$lib/i18n/i18n.svelte';
  import { speak } from '$lib/speech.svelte';
  import Button from '$components/Button.svelte';
  import Card from '$components/Card.svelte';
  import EmptyState from '$components/EmptyState.svelte';
  import ProgressBar from '$components/ProgressBar.svelte';
  import SampleBadge from '$components/SampleBadge.svelte';
  import ReferralCard from '$components/care/ReferralCard.svelte';

  type Text = Record<Locale, string>;
  type Item = Text & { code: string; options?: string[] };
  interface Due {
    items: Item[];
    concerns: Item[];
    weekly: Item[];
    confirm_first: Record<string, Text>;
    confirm: Item[];
    attribution: string;
  }
  interface Done {
    cards: CareCard[];
    ask_three?: boolean;
    skills_now?: string[];
    practise_next?: { code: string; activities: string[] }[];
  }

  let due = $state<Due | null>(null);
  let childId = $state('');
  let error = $state<string | null>(null);
  let loading = $state(true);
  let topic = $state<string | null>(null);
  let at = $state(0);
  let answers = $state<Record<string, string>>({});
  let done = $state<Done | null>(null);
  let activities = $state<Activity[]>([]);
  let busy = $state(false);
  let eventId = crypto.randomUUID();

  const weekly = $derived(page.url.searchParams.get('kind') === 'weekly');
  const questions = $derived.by<Item[]>(() => {
    if (!due) return [];
    if (topic)
      return [
        { ...due.confirm_first[topic]!, code: 'stopped', options: ['yes', 'no', 'not_sure'] },
        ...due.confirm
      ];
    if (weekly) return due.weekly;
    return [
      ...due.items.map((i) => ({ ...i, options: ['yes', 'not_yet', 'not_sure'] })),
      ...due.concerns.map((i) => ({ ...i, options: ['yes', 'no', 'not_sure'] }))
    ];
  });
  const q = $derived(questions[at]);
  const text = $derived(q ? named(q[i18n.locale]) : '');

  onMount(async () => {
    const asked = page.url.searchParams.get('topic');
    topic = asked && ['regression', 'name', 'hearing', 'gestures'].includes(asked) ? asked : null;
    const child = await loadChild();
    if (child) {
      childId = child.id;
      const r = await rest<Due>('GET', `/children/${child.id}/checkins/due`);
      due = r.data;
      error = r.error;
    }
    loading = false;
  });

  async function answer(value: string) {
    answers[q!.code] = value;
    if (at < questions.length - 1) at += 1;
    else await send();
  }
  async function send() {
    busy = true;
    const r = topic
      ? await rest<Done>('POST', `/children/${childId}/red-flag-3q`, {
          topic,
          client_event_id: eventId,
          ...answers
        })
      : await rest<Done>('POST', `/children/${childId}/checkins`, {
          kind: weekly ? 'weekly' : 'milestones',
          client_event_id: eventId,
          answers
        });
    busy = false;
    error = r.error;
    if (!r.data) return;
    if (r.data.ask_three) {
      begin('regression');
      return;
    }
    done = r.data;
    activities = (await library())?.items ?? [];
  }
  function begin(next: string | null) {
    topic = next;
    at = 0;
    answers = {};
    done = null;
    eventId = crypto.randomUUID();
  }
  const label = (code: string) => named(due?.items.find((i) => i.code === code)?.[i18n.locale] ?? '');
  const option = (code: string, v: string) =>
    code === 'stress'
      ? t(`stress.${v}`)
      : code === 'screen_minutes'
        ? t('common.minutes', { n: Number(v) })
        : t(`opt.${v}`);
</script>

<div class="page stack" data-testid="checkin">
  <h1>{t(topic ? 'checkin.three.title' : weekly ? 'checkin.weekly' : 'checkin.title')}</h1>
  {#if error}<p role="alert">{error}</p>{/if}
  {#if loading}
    <p aria-busy="true">{t('common.loading')}</p>
  {:else if !due}
    <EmptyState title={t('today.noChild')} />
  {:else if done}
    <div class="stack" data-testid="checkin-done">
      <p>{t('checkin.thanks')}</p>
      {#each done.cards as card (card.event_id ?? card.key)}<ReferralCard {card} />{/each}
      {#if done.skills_now?.length}
        <Card>
          <h2>{t('checkin.now')}</h2>
          <ul>
            {#each done.skills_now as c (c)}<li>{label(c)}</li>{/each}
          </ul>
        </Card>
      {/if}
      {#if done.practise_next?.length}
        <Card>
          <h2>{t('checkin.next')}</h2>
          {#each done.practise_next as p (p.code)}
            <p>{label(p.code)}</p>
            <div class="row">
              {#each p.activities as a (a)}
                <a href="/activity/{a}">
                  {named(activities.find((x) => x.id === a)?.title ?? t('common.start'))}
                </a>
              {/each}
            </div>
          {/each}
        </Card>
      {/if}
      <p class="muted">{t('checkin.notTest')}</p>
      <Button href="/today">{t('nav.today')}</Button>
    </div>
  {:else if q}
    <ProgressBar value={at} max={questions.length} />
    <Card>
      <div class="row top">
        <p class="q" aria-live="polite" data-testid="question">{text}</p>
        <button
          type="button"
          class="say"
          aria-label={t('readAloud.label')}
          onclick={() => speak(text, { roman: async () => q && named(q['ur-Latn']) })}
        >
          🔊
        </button>
      </div>
      <div class="stack">
        {#each q.options ?? [] as v (v)}
          <Button
            variant="ghost"
            block
            disabled={busy}
            aria-pressed={answers[q.code] === v}
            onclick={() => answer(v)}
            data-testid="opt-{v}"
          >
            {option(q.code, v)}
          </Button>
        {/each}
      </div>
    </Card>
    <div class="row">
      <Button variant="ghost" disabled={at === 0} onclick={() => (at -= 1)}>{t('common.back')}</Button>
    </div>
    <SampleBadge />
    {#if !weekly && !topic}<p class="muted small">{due.attribution}</p>{/if}
  {/if}
</div>

<style>
  .top {
    flex-wrap: nowrap;
    align-items: start;
  }
  .q {
    flex: 1;
    font-size: 1.25rem;
    font-weight: 600;
    min-block-size: 4em;
  }
  .say {
    min-inline-size: var(--touch);
    min-block-size: var(--touch);
    border: 0;
    border-radius: 50%;
    background: var(--c-primary-50);
    cursor: pointer;
  }
  .small {
    font-size: 0.8rem;
  }
</style>
