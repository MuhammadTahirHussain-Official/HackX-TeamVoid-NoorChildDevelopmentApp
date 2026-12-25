<script lang="ts" module>
  export interface RangeItem {
    id: number;
    start: string;
    end: string;
    tag: string;
    dow_mask: number;
  }
</script>

<script lang="ts">
  /** A short list of time ranges with a reason/context (screen times, best and hard times). */
  import { t } from '$lib/i18n/i18n.svelte';
  import Button from '$components/Button.svelte';
  let {
    items,
    tags,
    prefix,
    testid,
    max = 20,
    onsave
  }: {
    items: RangeItem[];
    tags: readonly string[];
    prefix: string;
    testid: string;
    max?: number;
    onsave: (items: RangeItem[]) => void;
  } = $props();

  const change = (id: number, patch: Partial<RangeItem>) =>
    onsave(items.map((i) => (i.id === id ? { ...i, ...patch } : i)));
  function add() {
    const id = Math.max(0, ...items.map((i) => i.id)) + 1;
    onsave([...items, { id, start: '10:00', end: '11:00', tag: tags[0] ?? 'other', dow_mask: 127 }]);
  }
</script>

<div class="stack" data-testid={testid}>
  {#each items as i (i.id)}
    <div class="item">
      <select
        aria-label={t('editor.kind')}
        value={i.tag}
        onchange={(e) => change(i.id, { tag: e.currentTarget.value })}
      >
        {#each tags as k (k)}<option value={k}>{t(`${prefix}.${k}`)}</option>{/each}
      </select>
      <div class="times">
        <input
          type="time"
          step="900"
          aria-label={t('editor.start')}
          value={i.start}
          onchange={(e) => e.currentTarget.value && change(i.id, { start: e.currentTarget.value })}
        />
        <input
          type="time"
          step="900"
          aria-label={t('editor.end')}
          value={i.end}
          onchange={(e) => e.currentTarget.value && change(i.id, { end: e.currentTarget.value })}
        />
        <button
          type="button"
          class="x"
          aria-label={t('editor.remove')}
          onclick={() => onsave(items.filter((x) => x.id !== i.id))}
        >
          ×
        </button>
      </div>
    </div>
  {/each}
  {#if items.length < max}
    <Button variant="ghost" block onclick={add} data-testid="{testid}-add">{t('range.add')}</Button>
  {/if}
</div>

<style>
  .item {
    display: grid;
    gap: var(--space-2);
  }
  .times {
    display: grid;
    grid-template-columns: 1fr 1fr auto;
    gap: var(--space-2);
  }
  input,
  select {
    inline-size: 100%;
    min-inline-size: 0;
  }
  .x {
    min-inline-size: var(--touch);
    min-block-size: var(--touch);
    border: 0;
    border-radius: 50%;
    background: var(--c-primary-50);
    font-size: 1.3rem;
    cursor: pointer;
  }
</style>
