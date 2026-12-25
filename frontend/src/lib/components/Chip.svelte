<script lang="ts" module>
  export type Domain =
    'communication' | 'play' | 'social' | 'motor' | 'self_care' | 'regulation' | 'routines';
</script>

<script lang="ts">
  import { t } from '$lib/i18n/i18n.svelte';
  let { domain, label }: { domain?: Domain; label?: string } = $props();
  const colours: Record<Domain, string> = {
    communication: 'var(--d-communication)',
    play: 'var(--d-play)',
    social: 'var(--d-social)',
    motor: 'var(--d-motor)',
    self_care: 'var(--d-selfcare)',
    regulation: 'var(--d-regulation)',
    routines: 'var(--d-routines)'
  };
</script>

<span class="chip" style:--chip={domain ? colours[domain] : 'var(--c-primary)'}>
  {label ?? (domain ? t(`domain.${domain}`) : '')}
</span>

<style>
  .chip {
    display: inline-flex;
    align-items: center;
    padding-inline: var(--space-3);
    min-block-size: 28px;
    border-radius: 999px;
    font-size: 0.85rem;
    font-weight: 600;
    color: color-mix(in srgb, var(--chip) 45%, black); /* readable on the tint for every area */
    background: color-mix(in srgb, var(--chip) 12%, white);
    border: 1px solid color-mix(in srgb, var(--chip) 35%, white);
  }
</style>
