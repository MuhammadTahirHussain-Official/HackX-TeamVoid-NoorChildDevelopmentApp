<script lang="ts">
  /** TimelineBuilder: one day on a 24-hour strip (drag to add) plus an accessible list of the same blocks. */
  import { t } from '$lib/i18n/i18n.svelte';
  import Button from '$components/Button.svelte';
  import { newBlock, pieces, shown, toMinutes, toTime, type EditBlock, type Scope } from '$lib/daytime';

  let {
    blocks = $bindable(),
    kinds,
    scope,
    dow = null,
    joinable = [],
    withEnergy = false,
    withMeals = false,
    onchange
  }: {
    blocks: EditBlock[];
    kinds: readonly string[];
    scope: Scope;
    dow?: number | null;
    joinable?: readonly string[];
    withEnergy?: boolean;
    withMeals?: boolean;
    onchange?: () => void;
  } = $props();

  const ANCHORS = ['breakfast', 'lunch', 'dinner', 'snack'];
  const COLOURS = ['#1E56C8', '#F57C00', '#8E24AA', '#43A047', '#00897B', '#5C6BC0', '#C2185B', '#6D4C41'];
  const mine = $derived(
    blocks
      .filter((b) => b.day_scope === scope && b.day_of_week === dow)
      .sort((a, b) => toMinutes(a.start) - toMinutes(b.start))
  );
  const colour = (kind: string) => COLOURS[Math.max(0, kinds.indexOf(kind)) % COLOURS.length];

  let strip = $state<HTMLElement | null>(null);
  let drag = $state<{ from: number; to: number } | null>(null);

  function edit(id: number, patch: Partial<EditBlock>) {
    blocks = blocks.map((b) => (b.id === id ? { ...b, ...patch } : b));
    onchange?.();
  }
  function add(start: string, end: string) {
    blocks = [
      ...blocks,
      newBlock({ start, end, kind: kinds[0] ?? 'other', day_scope: scope, day_of_week: dow })
    ];
    onchange?.();
  }
  function addNext() {
    const last = mine.at(-1);
    const from =
      last && toMinutes(last.end) > toMinutes(last.start) ? Math.min(toMinutes(last.end), 1380) : 540;
    add(toTime(from), shown(toTime(from + 60)));
  }
  function remove(id: number) {
    blocks = blocks.filter((b) => b.id !== id);
    onchange?.();
  }
  function changeKind(b: EditBlock, kind: string) {
    edit(b.id, {
      kind,
      can_include_child: joinable.includes(kind) && b.can_include_child,
      energy: kind === 'free' ? b.energy : null,
      meal_anchor: kind === 'meal' ? b.meal_anchor : null
    });
  }
  function minuteAt(e: PointerEvent): number {
    const box = strip!.getBoundingClientRect();
    return box.width ? Math.max(0, Math.min(1440, ((e.clientX - box.left) / box.width) * 1440)) : 0;
  }
  function down(e: PointerEvent) {
    const at = minuteAt(e);
    drag = { from: at, to: at };
    try {
      strip?.setPointerCapture?.(e.pointerId);
    } catch {
      /* the finger was already lifted */
    }
  }
  function up() {
    if (!drag) return;
    const from = Math.floor(Math.min(drag.from, drag.to) / 15) * 15;
    const to = Math.ceil(Math.max(drag.from, drag.to) / 15) * 15;
    drag = null;
    if (to - from >= 30) add(toTime(from), shown(toTime(to)));
  }
</script>

<div class="stack" data-testid="day-editor">
  <!-- The strip is an extra for touch and mouse; everything can also be done in the list below. -->
  <div
    class="strip"
    dir="ltr"
    role="img"
    aria-label={t('editor.strip')}
    bind:this={strip}
    onpointerdown={down}
    onpointermove={(e) => drag && (drag = { ...drag, to: minuteAt(e) })}
    onpointerup={up}
    onpointercancel={() => (drag = null)}
  >
    {#each mine as b (b.id)}
      {#each pieces(b.start, b.end) as p, i (i)}
        <span class="bar" style:left="{p.from}%" style:width="{p.size}%" style:background={colour(b.kind)}
        ></span>
      {/each}
    {/each}
    {#if drag}
      <span
        class="bar ghost"
        style:left="{(Math.min(drag.from, drag.to) / 1440) * 100}%"
        style:width="{(Math.abs(drag.to - drag.from) / 1440) * 100}%"
      ></span>
    {/if}
  </div>
  <div class="hours muted" dir="ltr" aria-hidden="true">
    <span>00</span><span>06</span><span>12</span><span>18</span><span>24</span>
  </div>
  {#each mine as b (b.id)}
    <div class="item" style:border-inline-start-color={colour(b.kind)} data-testid="block-row">
      <select
        aria-label={t('editor.kind')}
        value={b.kind}
        onchange={(e) => changeKind(b, e.currentTarget.value)}
      >
        {#each kinds as k (k)}<option value={k}>{t(`block.${k}`)}</option>{/each}
      </select>
      <div class="times">
        <input
          type="time"
          step="900"
          aria-label={t('editor.start')}
          value={b.start}
          onchange={(e) => edit(b.id, { start: e.currentTarget.value })}
        />
        <input
          type="time"
          step="900"
          aria-label={t('editor.end')}
          value={shown(b.end)}
          onchange={(e) => edit(b.id, { end: e.currentTarget.value })}
        />
        <button type="button" class="x" aria-label={t('editor.remove')} onclick={() => remove(b.id)}>
          ×
        </button>
      </div>
      {#if joinable.includes(b.kind)}
        <label class="check">
          <input
            type="checkbox"
            checked={b.can_include_child}
            onchange={(e) => edit(b.id, { can_include_child: e.currentTarget.checked })}
          />
          {t('editor.join')}
        </label>
      {/if}
      {#if withEnergy && b.kind === 'free'}
        <select
          aria-label={t('editor.energy')}
          value={b.energy ?? ''}
          onchange={(e) => edit(b.id, { energy: (e.currentTarget.value || null) as EditBlock['energy'] })}
        >
          <option value="">{t('editor.energy')}</option>
          {#each ['high', 'medium', 'low'] as e (e)}<option value={e}>{t(`energy.${e}`)}</option>{/each}
        </select>
      {/if}
      {#if withMeals && b.kind === 'meal'}
        <select
          aria-label={t('block.meal')}
          value={b.meal_anchor ?? ''}
          onchange={(e) => edit(b.id, { meal_anchor: e.currentTarget.value || null })}
        >
          <option value="">{t('block.meal')}</option>
          {#each ANCHORS as a (a)}<option value={a}>{t(`anchor.${a}`)}</option>{/each}
        </select>
      {/if}
    </div>
  {:else}
    <p class="muted">{t('editor.empty')}</p>
  {/each}
  <Button variant="ghost" block onclick={addNext} data-testid="add-block">{t('editor.add')}</Button>
</div>

<style>
  .strip {
    position: relative;
    block-size: 44px;
    border-radius: var(--radius-md);
    background: var(--c-primary-50);
    overflow: hidden;
    touch-action: pan-y;
    cursor: crosshair;
  }
  .bar {
    position: absolute;
    inset-block: 4px;
    border-radius: 6px;
    pointer-events: none;
  }
  .ghost {
    background: var(--c-primary);
    opacity: 0.4;
  }
  .hours {
    display: flex;
    justify-content: space-between;
    font-size: 0.75rem;
    margin-block-start: 2px;
  }
  .item {
    display: grid;
    gap: var(--space-2);
    padding: var(--space-2) var(--space-3);
    border-inline-start: 5px solid;
    border-radius: var(--radius-md);
    background: #fff;
  }
  .times {
    display: grid;
    grid-template-columns: 1fr 1fr auto;
    gap: var(--space-2);
  }
  .times input,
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
  .check {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    min-block-size: var(--touch);
  }
</style>
