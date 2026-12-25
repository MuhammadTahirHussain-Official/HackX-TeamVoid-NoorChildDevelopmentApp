<script lang="ts">
  import { onDestroy, onMount } from 'svelte';
  import { page } from '$app/state';
  import {
    care,
    library,
    loadChild,
    loadToday,
    named,
    rest,
    romanSteps,
    type Activity,
    type SessionEvent
  } from '$lib/care.svelte';
  import { t } from '$lib/i18n/i18n.svelte';
  import { speak, silence } from '$lib/speech.svelte';
  import Button from '$components/Button.svelte';
  import Card from '$components/Card.svelte';
  import EmptyState from '$components/EmptyState.svelte';
  import SampleBadge from '$components/SampleBadge.svelte';
  import DomainChip from '$components/care/DomainChip.svelte';
  import FeedbackSheet from '$components/care/FeedbackSheet.svelte';
  import StepArt from '$components/care/StepArt.svelte';
  import StuckSheet from '$components/care/StuckSheet.svelte';

  let all = $state<Activity[]>([]);
  let loading = $state(true);
  let step = $state(0);
  let stuck = $state(false);
  let feedback = $state(false);
  let saved = $state<'online' | 'queued' | null>(null);
  let video = $state(false);
  let left = $state(0);
  let timer: ReturnType<typeof setInterval> | undefined;

  const id = $derived(page.params.id ?? '');
  const slot = $derived(
    care.today?.days.flatMap((d) => d.slots).find((s) => s.id === page.url.searchParams.get('slot')) ?? null
  );
  const a = $derived(all.find((x) => x.id === id) ?? care.today?.activities[id] ?? null);
  const query = $derived(page.url.search);
  $effect(() => {
    void id;
    step = 0;
    video = false;
  });

  onMount(async () => {
    await Promise.all([
      care.today ? loadChild() : loadToday(),
      library().then((l) => (all = l?.items ?? []))
    ]);
    loading = false;
    // Opening it is the answer to the reminder: no more reminders, and no note to the other parent.
    if (slot?.mine && slot.status === 'planned')
      void rest('POST', '/me/notifications/read', { slot_id: slot.id });
  });
  onDestroy(() => {
    clearInterval(timer);
    silence();
  });
  function start(minutes: number) {
    clearInterval(timer);
    left = minutes * 60;
    timer = setInterval(() => {
      left -= 1;
      if (left <= 0) clearInterval(timer);
    }, 1000);
  }
  function onsaved(r: SessionEvent['response'], queued: boolean) {
    saved = queued ? 'queued' : 'online';
    if (r === 'not_engaged') stuck = true;
  }
  const clock = $derived(`${Math.floor(left / 60)}:${String(left % 60).padStart(2, '0')}`);
</script>

<div class="page stack" data-testid="player">
  <a href="/today">← {t('nav.today')}</a>
  {#if a}
    <h1>{named(a.title)}</h1>
    <div class="row">
      <DomainChip code={a.domain} />
      <span class="muted">
        {t('activity.level', { n: a.level })} · {t('common.minutes', { n: slot?.minutes || a.minutes[0] })}
      </span>
      <SampleBadge status={a.sample ? 'sample_unapproved' : 'approved'} />
    </div>
    <Card>
      <StepArt domain={a.domain} {step} />
      <p class="count muted">{t('activity.step', { n: step + 1, total: a.steps.length })}</p>
      <p class="step" aria-live="polite" data-testid="step">{named(a.steps[step])}</p>
      <div class="row controls">
        <Button variant="ghost" disabled={step === 0} onclick={() => (step -= 1)}>{t('common.back')}</Button>
        <Button
          variant="ghost"
          onclick={() => speak(named(a.steps[step]), { roman: async () => (await romanSteps(id))[step] })}
          aria-label={t('readAloud.label')}
        >
          🔊
        </Button>
        {#if step < a.steps.length - 1}
          <Button onclick={() => (step += 1)} data-testid="step-next">{t('common.next')}</Button>
        {:else}
          <Button variant="accent" onclick={() => (feedback = true)} data-testid="finish">
            {t('activity.finish')}
          </Button>
        {/if}
      </div>
    </Card>
    {#if saved}
      <p role="status" data-testid="saved">{t(saved === 'queued' ? 'feedback.queued' : 'feedback.thanks')}</p>
    {/if}
    <Button variant="accent" block onclick={() => (stuck = true)} data-testid="stuck">
      {t('stuck.title')}
    </Button>
    <Card>
      <h2>{t('activity.success')}</h2>
      <p>{named(a.success)}</p>
      <h2>{t('activity.materials')}</h2>
      <p>
        {a.materials.map((m) => t(`material.${m}`)).join(' · ') || t('activity.nothing')}{a.no_materials &&
        a.materials.length
          ? ` (${t('activity.orNothing')})`
          : ''}
      </p>
      <div class="row">
        {#if a.easier}<Button variant="ghost" href="/activity/{a.easier}{query}">
            {t('activity.easier')}
          </Button>{/if}
        {#if a.harder}<Button variant="ghost" href="/activity/{a.harder}{query}">
            {t('activity.harder')}
          </Button>{/if}
        <Button variant="ghost" onclick={() => start(slot?.minutes || a.minutes[0])}>
          {left > 0 ? clock : t('activity.timer')}
        </Button>
      </div>
    </Card>
    {#if a.youtube}
      <Card>
        {#if video}
          <iframe src="https://www.youtube-nocookie.com/embed/{a.youtube}" title={a.title} allowfullscreen
          ></iframe>
        {:else}
          <Button variant="ghost" onclick={() => (video = true)}>▶ {t('activity.youtube')}</Button>
          <p class="muted">{t('activity.youtubeNote')}</p>
        {/if}
      </Card>
    {/if}
    <FeedbackSheet
      bind:open={feedback}
      activityId={slot?.activity_id ?? a.id}
      slotId={slot?.status === 'planned' ? slot.id : null}
      date={slot?.date}
      minutes={a.minutes[0]}
      success={a.success}
      {onsaved}
    />
    <StuckSheet bind:open={stuck} activity={a.id} />
  {:else if loading}
    <p aria-busy="true">{t('common.loading')}</p>
  {:else}
    <EmptyState title={t('error.notFound')} />
  {/if}
</div>

<style>
  .step {
    font-size: 1.35rem;
    font-weight: 600;
    min-block-size: 4.5em;
  }
  .count {
    margin-block-end: 0;
  }
  .controls {
    justify-content: space-between;
  }
  iframe {
    inline-size: 100%;
    aspect-ratio: 16 / 9;
    border: 0;
  }
</style>
