<script lang="ts">
  /** Small weekly bar chart without a chart library. `of` draws the lighter planned bar behind the value. */
  interface Row {
    label: string;
    value: number | null;
    of?: number;
    note?: string;
  }
  let {
    rows,
    label,
    colour = 'var(--c-primary)'
  }: { rows: Row[]; label: string; colour?: string } = $props();
  const top = $derived(Math.max(1, ...rows.map((r) => Math.max(r.value ?? 0, r.of ?? 0))));
  const pct = (n: number) => `${(n / top) * 100}%`;
</script>

<div
  class="bars"
  role="img"
  aria-label="{label}: {rows.map((r) => `${r.label} ${r.value ?? '–'}`).join(', ')}"
>
  {#each rows as r (r.label)}
    <div class="col" title={r.note}>
      <b>{r.value ?? ''}</b>
      <div class="track">
        {#if r.of}<span class="of" style:block-size={pct(r.of)}></span>{/if}
        <span style:block-size={pct(r.value ?? 0)} style:background={colour}></span>
      </div>
      <small><bdi>{r.label}</bdi></small>
    </div>
  {/each}
</div>

<style>
  .bars {
    display: grid;
    grid-auto-flow: column;
    grid-auto-columns: 1fr;
    gap: var(--space-2);
    text-align: center;
    font-size: 0.8rem;
  }
  .track {
    position: relative;
    block-size: 110px;
    border-block-end: 1px solid #c5d3ef;
  }
  .track span {
    position: absolute;
    inset-block-end: 0;
    inset-inline: 15%;
    border-start-start-radius: 4px;
    border-start-end-radius: 4px;
  }
  .of {
    background: #dbe5fb;
  }
  b {
    display: block;
    min-block-size: 1.6em;
  }
</style>
