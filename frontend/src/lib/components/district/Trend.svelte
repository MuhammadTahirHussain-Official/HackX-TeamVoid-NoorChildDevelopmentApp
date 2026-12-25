<script lang="ts">
  /** One measure over the months: a 2px line, the last value labelled, and a crosshair for the others. */
  interface Point {
    label: string;
    value: number | null;
  }
  let { points, title, unit = '' }: { points: Point[]; title: string; unit?: string } = $props();
  const W = 460;
  const H = 170;
  const PAD = { l: 38, r: 46, t: 14, b: 26 };
  let at = $state<number | null>(null);
  const top = $derived.by(() => {
    const most = Math.max(1, ...points.map((p) => p.value ?? 0));
    if (unit === '%') return 100;
    const step = most <= 50 ? 10 : most <= 200 ? 50 : 100;
    return Math.ceil(most / step) * step;
  });
  const x = (i: number) =>
    points.length < 2 ? (W - PAD.r + PAD.l) / 2 : PAD.l + (i * (W - PAD.l - PAD.r)) / (points.length - 1);
  const y = (v: number) => H - PAD.b - (v * (H - PAD.t - PAD.b)) / top;
  const known = $derived(points.map((p, i) => ({ ...p, i })).filter((p) => p.value !== null));
  /** A month without a number leaves a gap; the line never invents one. */
  const path = $derived(
    known.map((p, k) => `${k && known[k - 1]!.i === p.i - 1 ? 'L' : 'M'}${x(p.i)},${y(p.value!)}`).join('')
  );
  const last = $derived(known.at(-1));
  const focus = $derived(at === null ? null : points[at]);
</script>

<figure dir="ltr">
  <figcaption dir="auto">{title}</figcaption>
  <svg
    viewBox="0 0 {W} {H}"
    role="img"
    aria-label="{title}: {points.map((p) => `${p.label} ${p.value ?? '–'}${unit}`).join(', ')}"
  >
    {#each [0, top / 2, top] as v (v)}
      <line class="grid" x1={PAD.l} x2={W - PAD.r} y1={y(v)} y2={y(v)} />
      <text class="tick" x={PAD.l - 8} y={y(v) + 4} text-anchor="end">{v}{unit}</text>
    {/each}
    {#if at !== null}<line class="cross" x1={x(at)} x2={x(at)} y1={PAD.t} y2={H - PAD.b} />{/if}
    <path d={path} />
    {#each known as p (p.i)}<circle cx={x(p.i)} cy={y(p.value!)} r="4.5" />{/each}
    {#each points as p, i (p.label)}
      <text class="tick" x={x(i)} y={H - 8} text-anchor="middle">{p.label}</text>
      <rect
        role="presentation"
        x={x(i) - (W - PAD.l) / points.length / 2}
        y="0"
        width={(W - PAD.l) / points.length}
        height={H}
        fill="transparent"
        onpointerenter={() => (at = i)}
        onpointerleave={() => (at = null)}
      />
    {/each}
    {#if last}<text class="end" x={x(last.i) + 10} y={y(last.value!) + 4}>{last.value}{unit}</text>{/if}
  </svg>
  {#if focus && at !== null}
    <div class="tip" style:left="{(x(at) / W) * 100}%">
      <strong>{focus.value ?? '–'}{focus.value === null ? '' : unit}</strong>
      {focus.label}
    </div>
  {/if}
</figure>

<style>
  figure {
    position: relative;
    margin: 0;
  }
  figcaption {
    font-size: 0.9rem;
    font-weight: 600;
  }
  svg {
    display: block;
    inline-size: 100%;
    block-size: auto;
  }
  .grid {
    stroke: var(--c-line);
  }
  .cross {
    stroke: var(--c-muted);
  }
  path {
    fill: none;
    stroke: var(--c-primary);
    stroke-width: 2;
    stroke-linejoin: round;
    stroke-linecap: round;
  }
  circle {
    fill: var(--c-primary);
    stroke: #fff;
    stroke-width: 2;
  }
  .tick {
    font-size: 11px;
    fill: var(--c-muted);
  }
  .end {
    font-size: 13px;
    font-weight: 700;
    fill: var(--c-text);
  }
  .tip {
    position: absolute;
    inset-block-start: 0;
    translate: -50%;
    padding: 4px 10px;
    border-radius: 8px;
    background: var(--c-text);
    color: #fff;
    font-size: 0.8rem;
    white-space: nowrap;
    pointer-events: none;
  }
</style>
