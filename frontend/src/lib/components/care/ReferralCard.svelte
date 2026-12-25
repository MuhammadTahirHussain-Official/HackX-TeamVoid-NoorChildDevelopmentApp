<script lang="ts">
  /** Referral, safety and crisis cards: approved template text from the server, shown exactly as written. */
  import { rest, type CareCard } from '$lib/care.svelte';
  import { t } from '$lib/i18n/i18n.svelte';
  import Button from '$components/Button.svelte';
  import SafetyCard from '$components/SafetyCard.svelte';
  let { card, onchange }: { card: CareCard; onchange?: () => void } = $props();

  let dismissing = $state(false);
  let reason = $state('');
  let tick = $state(false);
  let error = $state<string | null>(null);
  const LLM_OFF = ['emergency', 'emergency_missing', 'crisis', 'crisis_soft', 'safeguarding'];
  const variant = $derived(
    LLM_OFF.includes(card.key)
      ? ('crisis' as const)
      : card.tier === 'URGENT'
        ? ('urgent' as const)
        : card.tier === 'PROMPT'
          ? ('prompt' as const)
          : ('routine' as const)
  );

  async function set(status: string) {
    const body = status === 'dismissed_with_reason' ? { status, reason, emergency_tick: tick } : { status };
    const r = await rest('POST', `/referral-events/${card.event_id}/status`, body);
    error = r.error;
    if (!r.error) {
      dismissing = false;
      onchange?.();
    }
  }
</script>

<SafetyCard
  {variant}
  title={card.title}
  body={card.body}
  reviewStatus={card.sample ? 'sample_unapproved' : 'approved'}
>
  {#snippet actions()}
    {#if card.steps.length}
      <ol>
        {#each card.steps as s (s)}<li>{s}</li>{/each}
      </ol>
    {/if}
    {#each card.contacts as c (c.name)}
      <p>
        {c.name}
        {#if c.phone}<a href="tel:{c.phone}"><bdi>{c.phone}</bdi></a>{/if}
      </p>
    {:else}
      <p class="muted">{t('support.none')}</p>
    {/each}
    {#if card.event_id}
      {#if card.status === 'new' || card.status === 'seen'}
        <Button onclick={() => set('acknowledged')} data-testid="card-ack">{t('card.ack')}</Button>
      {/if}
      <Button variant="ghost" onclick={() => set('booked')}>{t('card.booked')}</Button>
      <Button variant="ghost" onclick={() => (dismissing = !dismissing)}>{t('card.dismiss')}</Button>
    {/if}
    {#if dismissing}
      <div class="stack form">
        <label for="why-{card.event_id}">{t('card.why')}</label>
        <input id="why-{card.event_id}" bind:value={reason} maxlength="200" />
        {#if card.tier === 'URGENT'}
          <label class="row"><input type="checkbox" bind:checked={tick} /> {t('card.tick')}</label>
        {/if}
        <Button
          disabled={!reason.trim() || (card.tier === 'URGENT' && !tick)}
          onclick={() => set('dismissed_with_reason')}
        >
          {t('common.save')}
        </Button>
      </div>
    {/if}
    {#if error}<p role="alert">{error}</p>{/if}
  {/snippet}
</SafetyCard>

<style>
  ol,
  .form {
    inline-size: 100%;
    margin-block: 0;
    padding-inline-start: var(--space-5);
  }
  .form {
    padding-inline-start: 0;
  }
  p {
    inline-size: 100%;
    margin: 0;
  }
</style>
