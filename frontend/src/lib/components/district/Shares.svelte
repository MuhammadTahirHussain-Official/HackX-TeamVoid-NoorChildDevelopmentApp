<script lang="ts">
  /** Shares of one whole as thin bars. A group that is too small says so instead of showing a number. */
  import { t } from '$lib/i18n/i18n.svelte';
  import type { Cell } from '$lib/district';
  let {
    cells,
    prefix,
    least,
    inOrder = false
  }: { cells: Cell[]; prefix: string; least: number; inOrder?: boolean } = $props();
  const rows = $derived(inOrder ? cells : [...cells].sort((a, b) => (b.pct ?? -1) - (a.pct ?? -1)));
  const text = (c: Cell) => `${c.at_least ? '≥ ' : ''}${c.pct}%`;
</script>

<ul>
  {#each rows as c (c.key)}
    <li title={c.hidden ? undefined : t('district.about', { n: c.n ?? 0, least: c.at_least ? '≥ ' : '' })}>
      <span>{t(`${prefix}.${c.key}`)}</span>
      {#if c.hidden}
        <small>{t('district.hidden', { n: least })}</small>
      {:else}
        <span class="track"><i style:inline-size="{Math.min(100, c.pct ?? 0)}%"></i></span>
        <strong><bdi>{text(c)}</bdi></strong>
      {/if}
    </li>
  {/each}
</ul>

<style>
  ul {
    list-style: none;
    margin: 0;
    padding: 0;
  }
  li {
    display: grid;
    grid-template-columns: minmax(8rem, 12rem) 1fr 3.6rem;
    gap: var(--space-3);
    align-items: center;
    min-block-size: 36px;
    border-radius: 8px;
  }
  li:hover {
    background: var(--c-primary-50);
  }
  .track {
    display: block;
    block-size: 14px;
    border-radius: 0 4px 4px 0;
    background: #edf1f9;
  }
  i {
    display: block;
    block-size: 100%;
    background: var(--c-primary);
    border-start-end-radius: 4px;
    border-end-end-radius: 4px;
    print-color-adjust: exact;
  }
  strong {
    text-align: end;
    font-variant-numeric: tabular-nums;
  }
  small {
    grid-column: 2 / -1;
    color: var(--c-muted);
  }
  @media (max-width: 480px) {
    li {
      grid-template-columns: 1fr 3.6rem;
      padding-block: var(--space-2);
    }
    .track {
      grid-row: 2;
      grid-column: 1 / -1;
    }
    small {
      grid-column: 1 / -1;
    }
  }
</style>
