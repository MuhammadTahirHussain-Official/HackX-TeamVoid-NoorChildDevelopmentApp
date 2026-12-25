<script lang="ts">
  /** Simple drawn scene until the illustrations arrive (ASSETS_NEEDED.md). Adult and child, never a photo. */
  let { domain, step }: { domain: string; step: number } = $props();
  const things: Record<string, string> = {
    ENG: '😊',
    COM: '💬',
    PLY: '🧸',
    DLS: '🥄',
    REG: '🌙',
    RDG: '📖',
    OUT: '⚽'
  };
  const gap = $derived([60, 44, 30][Math.min(step, 2)] ?? 30);
</script>

<svg viewBox="0 0 320 140" role="presentation" aria-hidden="true">
  <rect width="320" height="140" rx="18" fill="var(--c-primary-50)" />
  <ellipse cx="160" cy="124" rx="130" ry="10" fill="#fff" />
  <g transform="translate({160 - gap - 34} 0)">
    <path d="M10 122c0-44 48-44 48 0" fill="#1e56c8" /><circle cx="34" cy="58" r="18" fill="#e8b98f" />
    <path d="M14 62c-2-34 42-34 40 0-4-14-36-14-40 0" fill="#163f94" />
  </g>
  <g transform="translate({160 + gap} 0)">
    <path d="M4 122c0-30 34-30 34 0" fill="#f5be2b" /><circle cx="21" cy="82" r="15" fill="#f1c9a3" />
    <path d="M7 80c0-22 28-22 28 0-6-8-22-8-28 0" fill="#3b2a20" />
  </g>
  <text x="160" y="108" font-size="30" text-anchor="middle">{things[domain] ?? '⭐'}</text>
</svg>

<style>
  svg {
    inline-size: 100%;
    max-block-size: 190px;
  }
</style>
