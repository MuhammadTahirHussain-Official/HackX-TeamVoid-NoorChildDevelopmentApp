<script lang="ts">
  /** After four weeks: go on, or take a break. Going on only makes a proposal; a parent still accepts it. */
  import { rest, waitForRun, type Month, type Run } from '$lib/care.svelte';
  import { t } from '$lib/i18n/i18n.svelte';
  import Button from '$components/Button.svelte';
  import Card from '$components/Card.svelte';
  let { month, ondone }: { month: Month; ondone: (goOn: boolean) => void } = $props();
  let busy = $state<'' | 'yes' | 'no'>('');
  let error = $state<string | null>(null);

  async function decide(goOn: boolean) {
    busy = goOn ? 'yes' : 'no';
    error = null;
    const r = await rest<Run | null>('POST', `/month-reviews/${month.id}/decision`, { go_on: goOn });
    if (r.data) await waitForRun(r.data);
    busy = '';
    error = r.error;
    // Already answered by the other parent: show the newest state instead of the question.
    if (!r.error || r.status === 409) ondone(goOn);
  }
</script>

<Card>
  <div class="stack" data-testid="month-card">
    <h2>{t('month.title')}</h2>
    {#if month.done > 0}<p>{t('month.done', { n: month.done })}</p>{/if}
    <p>
      {t(month.target > month.target_before ? 'month.more' : 'month.same', { n: month.target })}
    </p>
    <p class="muted">{t('month.how')}</p>
    {#if busy === 'yes'}<p role="status" aria-busy="true">{t('plan.making')}</p>{/if}
    {#if error}<p role="alert">{error}</p>{/if}
    <div class="row">
      <Button disabled={busy !== ''} onclick={() => decide(true)} data-testid="month-yes">
        {t('month.yes')}
      </Button>
      <Button variant="ghost" disabled={busy !== ''} onclick={() => decide(false)} data-testid="month-no">
        {t('month.no')}
      </Button>
    </div>
  </div>
</Card>
