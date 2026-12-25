<script lang="ts">
  import type { Snippet } from 'svelte';
  let {
    children,
    padded = true,
    as = 'section'
  }: { children: Snippet; padded?: boolean; as?: string } = $props();
</script>

<svelte:element this={as} class="card glass" class:padded>{@render children()}</svelte:element>

<style>
  .card {
    border-radius: var(--radius-lg);
    box-shadow: var(--shadow-card);
    border: 1px solid var(--c-line);
  }
  .card > :global(:first-child) {
    margin-block-start: 0;
  }
  .card > :global(:last-child) {
    margin-block-end: 0;
  }
  .padded {
    padding: 20px;
  }
</style>
