<script lang="ts">
  /** Daily Adjust Agent: tell Noor what changed, look at the suggestion, then say yes or not now. */
  import { aiAllowed, allowAi, memberName, named, rest, type CareCard } from '$lib/care.svelte';
  import { t } from '$lib/i18n/i18n.svelte';
  import Badge from '$components/Badge.svelte';
  import Button from '$components/Button.svelte';
  import Sheet from '$components/Sheet.svelte';
  import ReferralCard from './ReferralCard.svelte';

  interface Change {
    kind: 'later' | 'easier' | 'other' | 'skip';
    title: string;
    at: string;
    start: string | null;
    new_title: string | null;
    member: string | null;
  }
  interface Answer {
    status: 'card' | 'nothing' | 'ready';
    cards?: CareCard[];
    sign?: string | null;
    by?: 'ai' | 'rules';
    others_checked?: boolean;
    proposal_id?: string;
    changes?: Change[];
  }
  let {
    open = $bindable(false),
    childId,
    onchange
  }: { open?: boolean; childId: string; onchange: () => void } = $props();
  const EXAMPLES = ['guests', 'sick', 'tired', 'late'];
  let text = $state('');
  let answer = $state<Answer | null>(null);
  let busy = $state(false);
  let error = $state<string | null>(null);
  let ai = $state(true);
  $effect(() => {
    if (!open) return;
    text = '';
    answer = null;
    error = null;
    void aiAllowed().then((yes) => (ai = yes));
  });

  async function ask(e?: Event) {
    e?.preventDefault();
    busy = true;
    const r = await rest<Answer>('POST', `/children/${childId}/day-adjust`, { text: text.trim() });
    busy = false;
    error = r.error;
    answer = r.data;
  }
  /** The parent's own tap is the permission; then the same words are looked at again, now by the AI. */
  async function turnOn() {
    busy = true;
    error = await allowAi();
    ai = !error;
    busy = false;
    if (ai) await ask();
  }
  async function decide(accept: boolean) {
    busy = true;
    const r = await rest('POST', `/proposals/${answer!.proposal_id}/decision`, { accept });
    busy = false;
    error = r.error;
    if (r.error) answer = null;
    else open = false;
    onchange();
  }
</script>

<Sheet bind:open title={t('adjust.title')}>
  <div class="stack" data-testid="day-sheet">
    {#if error}<p role="alert">{error}</p>{/if}
    {#if !answer}
      <form class="stack" onsubmit={ask}>
        <label for="changed">{t('adjust.what')}</label>
        <textarea id="changed" rows="3" maxlength="500" bind:value={text} data-testid="day-text"></textarea>
        <div class="row">
          {#each EXAMPLES as x (x)}
            <button type="button" class="pill" onclick={() => (text = t(`adjust.example.${x}`))}>
              {t(`adjust.example.${x}`)}
            </button>
          {/each}
        </div>
        <p class="muted">{t('adjust.note')}</p>
        {#if !ai}
          <p>{t('adjust.aiOff')} <a href="/privacy">{t('privacy.open')}</a></p>
          <Button block disabled={busy || text.trim().length < 3} onclick={turnOn} data-testid="day-ai-on">
            {t(busy ? 'adjust.thinking' : 'adjust.aiOn')}
          </Button>
        {/if}
        <Button
          type="submit"
          block
          variant={ai ? 'primary' : 'ghost'}
          disabled={busy || text.trim().length < 3}
          data-testid="day-ask"
        >
          {t(busy ? 'adjust.thinking' : ai ? 'adjust.ask' : 'adjust.askRules')}
        </Button>
      </form>
    {:else if answer.status === 'card'}
      {#each answer.cards ?? [] as card (card.key)}<ReferralCard {card} />{/each}
    {:else}
      {#if answer.sign}<p>{t('adjust.sign')} <a href="/urgent-signs">{t('safety.urgent.title')}</a></p>{/if}
      {#if answer.status === 'nothing'}
        <p>{t('adjust.nothing')}</p>
        <Button variant="ghost" block onclick={() => (open = false)}>{t('common.close')}</Button>
      {:else}
        <p>{t('adjust.ready')} <Badge>{t(`adjust.by.${answer.by}`)}</Badge></p>
        <ul class="plain">
          {#each answer.changes ?? [] as c, i (i)}
            <li data-testid="day-change">
              <strong>{named(c.title)}</strong> · <bdi>{c.at}</bdi><br />
              {t(`adjust.kind.${c.kind === 'other' && c.start ? 'otherAt' : c.kind}`, {
                time: c.start ?? '',
                title: named(c.new_title ?? ''),
                name: c.member ? memberName(c.member) : ''
              })}
            </li>
          {/each}
        </ul>
        {#if answer.others_checked}<p class="muted">{t('adjust.checked')}</p>{/if}
        <div class="row">
          <Button disabled={busy} onclick={() => decide(true)} data-testid="day-yes">{t('plan.yes')}</Button>
          <Button variant="ghost" disabled={busy} onclick={() => decide(false)} data-testid="day-no">
            {t('plan.notNow')}
          </Button>
        </div>
      {/if}
    {/if}
  </div>
</Sheet>

<style>
  textarea {
    inline-size: 100%;
    padding-block: var(--space-2);
  }
  .pill {
    min-block-size: var(--touch);
    padding-inline: var(--space-3);
    border: 1px solid var(--c-primary);
    border-radius: 999px;
    background: #fff;
    cursor: pointer;
  }
  .plain {
    list-style: none;
    padding: 0;
  }
  li {
    padding-block: var(--space-3);
    border-block-end: 1px solid var(--c-line);
  }
</style>
