<script lang="ts">
  /** Everything Noor told this adult; texts come from fixed keys, so nothing private is stored in a notification. */
  import { onMount } from 'svelte';
  import { noteText, rest } from '$lib/care.svelte';
  import { shortDateTime } from '$lib/dates';
  import { i18n, t } from '$lib/i18n/i18n.svelte';
  import Badge from '$components/Badge.svelte';
  import EmptyState from '$components/EmptyState.svelte';

  interface Item {
    id: string;
    type: string;
    urgent: boolean;
    link: string | null;
    created_at: string;
    time: string | null;
    read: boolean;
  }
  let items = $state<Item[] | null>(null);
  let error = $state<string | null>(null);
  onMount(async () => {
    const r = await rest<{ items: Item[] }>('GET', '/me/notifications');
    items = r.data?.items ?? [];
    error = r.error;
    if (items.some((i) => !i.read)) await rest('POST', '/me/notifications/read');
  });
</script>

<div class="page stack">
  <h1>{t('inbox.title')}</h1>
  {#if error}<p role="alert">{error}</p>{/if}
  {#if !items}
    <p aria-busy="true" class="muted">{t('common.loading')}</p>
  {:else}
    {#each items as n (n.id)}
      <a class="note" class:unread={!n.read} href={n.link?.startsWith('/') ? n.link : undefined}>
        <strong>{noteText(n)}</strong>
        {#if !n.read}<Badge tone={n.urgent ? 'warn' : 'info'}>{t('inbox.new')}</Badge>{/if}
        <small class="muted"><bdi>{shortDateTime(n.created_at, i18n.locale)}</bdi></small>
      </a>
    {:else}
      {#if !error}<EmptyState title={t('inbox.empty')} />{/if}
    {/each}
  {/if}
</div>

<style>
  .note {
    display: grid;
    grid-template-columns: 1fr auto;
    gap: 2px var(--space-3);
    align-items: center;
    padding: var(--space-3) var(--space-4);
    border: 1px solid var(--c-line);
    border-radius: var(--radius-lg);
    background: #fff;
    color: var(--c-text);
    text-decoration: none;
  }
  .note + :global(.note) {
    margin-block-start: var(--space-2);
  }
  .note strong {
    font-weight: 500;
  }
  .unread strong {
    font-weight: 700;
  }
  small {
    grid-column: 1;
  }
</style>
