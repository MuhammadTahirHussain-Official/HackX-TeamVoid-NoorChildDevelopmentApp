<script lang="ts">
  /** Simple mode (§17.1): today's list with very large buttons, read aloud, Done / Didn't happen. */
  import { onMount } from 'svelte';
  import { care, loadToday, named, romanSteps, sendSession, type Slot } from '$lib/care.svelte';
  import { t } from '$lib/i18n/i18n.svelte';
  import { simpleView } from '$lib/simple';
  import { speak } from '$lib/speech.svelte';
  import Button from '$components/Button.svelte';
  import EmptyState from '$components/EmptyState.svelte';
  import ReferralCard from '$components/care/ReferralCard.svelte';
  import type { CareCard } from '$lib/care.svelte';

  let loading = $state(true);
  let error = $state<string | null>(null);
  let cards = $state<CareCard[]>([]);
  const slots = $derived((care.today?.days[0]?.slots ?? []).filter((s) => s.activity_id));
  onMount(async () => {
    error = await loadToday();
    loading = false;
  });
  async function answer(s: Slot, done: boolean) {
    const r = await sendSession({
      client_event_id: crypto.randomUUID(),
      slot_id: s.id,
      activity_id: s.activity_id!,
      date: s.date,
      occurred_at: new Date().toISOString(),
      response: done ? 'engaged' : 'did_not_happen'
    });
    error = r.error;
    cards = r.cards;
    if (!r.error) s.status = done ? 'done' : 'skipped';
  }
  const steps = (s: Slot) => (care.today?.activities[s.activity_id!]?.steps ?? []).map((x) => named(x));
</script>

<div class="page stack big">
  <h1>{t('simple.title')}</h1>
  {#if error}<p role="alert">{error}</p>{/if}
  {#each cards as card (card.key)}<ReferralCard {card} />{/each}
  {#if loading}<p aria-busy="true">{t('common.loading')}</p>{/if}
  {#each slots as s (s.id)}
    <article class="glass stack" data-testid="simple-slot">
      <h2><bdi>{s.start}</bdi> · {named(s.title)}</h2>
      <ol>
        {#each steps(s) as step (step)}<li>{step}</li>{/each}
      </ol>
      <Button
        variant="ghost"
        block
        onclick={() =>
          speak([named(s.title), ...steps(s)].join('. '), {
            roman: async () => (await romanSteps(s.activity_id ?? '')).join('. ')
          })}
      >
        🔊 {t('readAloud.label')}
      </Button>
      {#if s.status === 'planned'}
        <Button block onclick={() => answer(s, true)}>✅ {t('common.done')}</Button>
        <Button variant="ghost" block onclick={() => answer(s, false)}>{t('response.did_not_happen')}</Button>
      {:else}
        <p role="status"><strong>{t(`slot.${s.status}`)}</strong></p>
      {/if}
    </article>
  {:else}
    {#if !loading}<EmptyState title={t('today.free')} />{/if}
  {/each}
  <a href="/today" onclick={() => simpleView(false)}>{t('nav.today')}</a>
</div>

<style>
  .big {
    font-size: 1.25rem;
  }
  article {
    padding: var(--space-4);
    border-radius: var(--radius-lg);
    box-shadow: var(--shadow-card);
  }
  .big :global(.btn) {
    min-block-size: 64px;
  }
</style>
