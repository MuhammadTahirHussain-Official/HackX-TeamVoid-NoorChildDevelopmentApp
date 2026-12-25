<script lang="ts">
  /** A play time that is waiting, or a kind note about the other parent, on every page while Noor is open. */
  import { onMount } from 'svelte';
  import { noteText, rest } from '$lib/care.svelte';
  import { t } from '$lib/i18n/i18n.svelte';
  import Button from '$components/Button.svelte';

  interface Item {
    id: string;
    type: string;
    read: boolean;
    created_at: string;
    time: string | null;
  }
  /** Minutes a line stays useful: a reminder until the next one is due, the note about the other parent a while. */
  const FRESH: Record<string, number> = { activity_soon: 30, activity_due: 15, partner_check: 180 };
  const fresh = (i: Item) => Date.now() - Date.parse(i.created_at) < (FRESH[i.type] ?? 0) * 60_000;
  let item = $state<Item | null>(null);
  async function look() {
    if (document.hidden || !navigator.onLine) return;
    const r = await rest<{ items: Item[] }>('GET', '/me/notifications');
    if (!r.data) return;
    const open = r.data.items.filter((i) => !i.read && fresh(i));
    item = open.find((i) => i.type === 'activity_due') ?? open[0] ?? null; // what is due now comes first
  }
  async function seen() {
    const id = item?.id;
    item = null;
    await rest('POST', '/me/notifications/read', { id });
  }
  onMount(() => {
    void look();
    const every = setInterval(() => void look(), 60_000);
    return () => clearInterval(every);
  });
</script>

{#if item}
  <div class="bar" role="status" data-testid="reminder" data-type={item.type}>
    <p>{noteText(item)}</p>
    {#if item.type === 'activity_due'}
      <Button href="/today" data-testid="reminder-open">{t('notify.open')}</Button>
      <Button variant="ghost" onclick={seen} data-testid="reminder-later">{t('notify.notNow')}</Button>
    {:else}<Button onclick={seen}>{t('notify.started')}</Button>{/if}
  </div>
{/if}

<style>
  .bar {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-3);
    margin: var(--space-3) var(--space-4) 0;
    padding: var(--space-3) var(--space-4);
    border-radius: var(--radius-lg);
    background: #fff4d6;
    color: var(--c-text);
  }
  p {
    flex: 1 1 14rem;
    margin: 0;
    font-weight: 600;
  }
</style>
