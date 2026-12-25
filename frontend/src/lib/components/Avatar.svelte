<script lang="ts" module>
  /** Illustrated avatar only. There is deliberately no image/photo prop (no child photos anywhere). */
  export const AVATARS = ['sun', 'moon', 'star', 'kite', 'tree', 'fish', 'cat', 'bird'] as const;
  /** The team's drawings, fixed files only. Other codes keep the simple coloured figure. */
  const FIGURE = new Set<string>([
    ...AVATARS,
    ...Array.from({ length: 12 }, (_, i) => `avatar-${String(i + 1).padStart(2, '0')}`)
  ]);
  const ART: Record<string, string> = {
    'avatar-01': 'kite-boy',
    'avatar-02': 'star-girl',
    'avatar-03': 'fish-toddler',
    'avatar-04': 'bird-child',
    mother: 'sun-mother',
    father: 'moon-father',
    grandmother: 'tree-grandmother'
  };
</script>

<script lang="ts">
  let { name, avatar = null, size = 40 }: { name: string; avatar?: string | null; size?: number } = $props();
  const palette = ['#1E56C8', '#F57C00', '#8E24AA', '#43A047', '#00897B', '#5C6BC0', '#F9A825', '#C2185B'];
  const idx = $derived(
    [...(avatar ?? name)].reduce((a, c) => (a + (c.codePointAt(0) ?? 0)) % palette.length, 0)
  );
  const art = $derived(avatar ? ART[avatar] : undefined);
  const initial = $derived([...name.trim()][0] ?? '?');
</script>

<span class="avatar" style:--sz="{size}px" style:--bg={palette[idx]} role="img" aria-label={name}>
  {#if art}
    <span class="art" style:background-image="url(/illustrations/avatars/{art}.webp)" aria-hidden="true"
    ></span>
  {:else if avatar && FIGURE.has(avatar)}
    <svg viewBox="0 0 40 40" aria-hidden="true">
      <circle cx="20" cy="20" r="20" fill="var(--bg)" /><circle cx="20" cy="16" r="7" fill="#FFE0B2" /><path
        d="M8 36c2-8 22-8 24 0"
        fill="#FFE0B2"
      /><circle cx="17.5" cy="15" r="1" fill="#1B2540" /><circle cx="22.5" cy="15" r="1" fill="#1B2540" />
    </svg>
  {:else}
    <span aria-hidden="true">{initial}</span>
  {/if}
</span>

<style>
  .avatar {
    inline-size: var(--sz);
    block-size: var(--sz);
    border-radius: 50%;
    background: var(--bg);
    color: #fff;
    display: inline-grid;
    place-items: center;
    font-weight: 700;
    overflow: hidden;
    flex: none;
  }
  .art {
    background: #e6effd center 40% / 132% no-repeat;
  }
  .art,
  svg {
    inline-size: 100%;
    block-size: 100%;
  }
</style>
