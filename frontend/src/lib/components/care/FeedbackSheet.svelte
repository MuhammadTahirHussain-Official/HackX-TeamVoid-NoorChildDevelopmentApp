<script lang="ts">
  /** Two taps are enough (≤ 20 s). Everything after the first row is optional. */
  import { care, isoToday, named, sendSession, type CareCard, type SessionEvent } from '$lib/care.svelte';
  import { t } from '$lib/i18n/i18n.svelte';
  import Button from '$components/Button.svelte';
  import Sheet from '$components/Sheet.svelte';
  import ReferralCard from './ReferralCard.svelte';
  let {
    open = $bindable(false),
    activityId,
    slotId = null,
    date = isoToday(),
    minutes,
    success,
    onsaved
  }: {
    open?: boolean;
    activityId: string;
    slotId?: string | null;
    date?: string;
    minutes?: number;
    success?: string;
    onsaved?: (response: SessionEvent['response'], queued: boolean) => void;
  } = $props();

  const RESPONSES = [
    ['engaged', '😀'],
    ['partly_engaged', '🙂'],
    ['not_engaged', '😕'],
    ['did_not_happen', '⏭️']
  ] as const;
  const TAGS = [
    'new_word',
    'new_gesture',
    'looked_at_me',
    'asked_more',
    'took_turn',
    'got_upset',
    'ran_away',
    'covered_ears',
    'wanted_phone'
  ];
  const CONTEXT = ['tired', 'hungry', 'unwell', 'after_therapy', 'tv_on', 'visitors'];
  const SKIPS = ['no_time', 'child_unwell', 'child_not_in_mood', 'guests', 'forgot', 'i_was_tired', 'other'];
  const offline = $derived(care.members.filter((m) => m.account_state !== 'active'));

  let response = $state<SessionEvent['response'] | null>(null);
  let ease = $state<number | null>(null);
  let worked = $state(false);
  let tags = $state<string[]>([]);
  let context = $state<string[]>([]);
  let skip = $state<string | null>(null);
  let note = $state('');
  let led = $state('');
  let busy = $state(false);
  let error = $state<string | null>(null);
  let cards = $state<CareCard[]>([]);
  let eventId = '';
  $effect(() => {
    if (!open) return;
    eventId = crypto.randomUUID();
    response = ease = skip = error = null;
    worked = false;
    tags = [];
    context = [];
    cards = [];
    note = led = '';
  });

  async function save() {
    if (!response) return;
    busy = true;
    const missed = response === 'did_not_happen';
    const r = await sendSession({
      client_event_id: eventId,
      slot_id: slotId,
      activity_id: activityId,
      date,
      occurred_at: new Date().toISOString(),
      response,
      success: !missed && worked,
      skip_reason: missed ? skip : null,
      ...(missed ? {} : { tags, context, ...(ease ? { ease } : {}) }),
      ...(slotId ? {} : { minutes: missed ? 0 : (minutes ?? 10), ...(led ? { led_by: led } : {}) }),
      ...(note.trim() ? { note: note.trim() } : {})
    });
    busy = false;
    error = r.error;
    if (r.error) return;
    cards = r.cards;
    const here = care.today?.days.flatMap((d) => d.slots).find((s) => s.id === slotId);
    if (here) here.status = missed ? 'skipped' : response === 'partly_engaged' ? 'partly_done' : 'done';
    onsaved?.(response, r.queued);
    if (!cards.length) open = false;
  }
</script>

<Sheet bind:open title={t('feedback.title')}>
  <div class="stack" data-testid="feedback">
    {#if cards.length}
      {#each cards as card (card.key)}
        <ReferralCard {card} />
        {#if card.topic}<Button href="/checkin?topic={card.topic}">{t('checkin.three.start')}</Button>{/if}
      {/each}
      <Button variant="ghost" onclick={() => (open = false)}>{t('common.done')}</Button>
    {:else}
      <div class="faces" role="group" aria-label={t('feedback.how')}>
        {#each RESPONSES as [code, face] (code)}
          <button
            type="button"
            aria-pressed={response === code}
            onclick={() => (response = code)}
            data-testid="resp-{code}"
          >
            <span aria-hidden="true">{face}</span>{t(`response.${code}`)}
          </button>
        {/each}
      </div>
      {#if response === 'did_not_happen'}
        <p>{t('feedback.noShame')}</p>
        <div class="row">
          {#each SKIPS as s (s)}
            <button type="button" class="pill" aria-pressed={skip === s} onclick={() => (skip = s)}>
              {t(`skip.${s}`)}
            </button>
          {/each}
        </div>
      {:else if response}
        <div class="row" role="group" aria-label={t('feedback.ease')}>
          <span>{t('feedback.ease')}</span>
          {#each [1, 2, 3] as n (n)}
            <button type="button" class="pill" aria-pressed={ease === n} onclick={() => (ease = n)}>
              {t(`ease.${n}`)}
            </button>
          {/each}
        </div>
        {#if success}
          <label class="row"><input type="checkbox" bind:checked={worked} /> {named(success)}</label>
        {/if}
        <details>
          <summary>{t('feedback.more')}</summary>
          <div class="row pills">
            {#each TAGS as x (x)}
              <label class="pill">
                <input type="checkbox" value={x} bind:group={tags} />
                {t(`tag.${x}`)}
              </label>
            {/each}
          </div>
          <p>{t('feedback.context')}</p>
          <div class="row pills">
            {#each CONTEXT as x (x)}
              <label class="pill">
                <input type="checkbox" value={x} bind:group={context} />
                {t(`context.${x}`)}
              </label>
            {/each}
          </div>
        </details>
      {/if}
      {#if !slotId && offline.length}
        <label for="led">{t('feedback.who')}</label>
        <select id="led" bind:value={led}>
          <option value="">{t('feedback.me')}</option>
          {#each offline as m (m.id)}<option value={m.id}>{m.display_name}</option>{/each}
        </select>
      {/if}
      {#if response}
        <label for="note">{t('feedback.note')}</label>
        <textarea id="note" rows="2" maxlength="500" bind:value={note}></textarea>
      {/if}
      {#if error}<p role="alert">{error}</p>{/if}
      <Button block disabled={!response || busy} onclick={save} data-testid="feedback-save">
        {t('common.save')}
      </Button>
    {/if}
  </div>
</Sheet>

<style>
  .faces {
    display: grid;
    grid-template-columns: repeat(2, 1fr);
    gap: var(--space-2);
  }
  .faces button,
  .pill {
    min-block-size: var(--touch);
    border: 2px solid #c5d3ef;
    border-radius: var(--radius-md);
    background: #fff;
    color: var(--c-text);
    cursor: pointer;
    font-weight: 600;
  }
  .faces span {
    display: block;
    font-size: 1.8rem;
  }
  .pill {
    display: inline-flex;
    align-items: center;
    gap: var(--space-1);
    padding-inline: var(--space-3);
    border-radius: 999px;
    margin: 0;
  }
  [aria-pressed='true'],
  .pill:has(input:checked) {
    border-color: var(--c-primary);
    background: var(--c-primary-50);
  }
  textarea {
    inline-size: 100%;
  }
</style>
