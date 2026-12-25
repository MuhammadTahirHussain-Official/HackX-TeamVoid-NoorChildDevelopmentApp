<script lang="ts">
  import type { Snippet } from 'svelte';
  import { t } from '$lib/i18n/i18n.svelte';
  let {
    open = $bindable(false),
    title,
    children
  }: { open?: boolean; title: string; children: Snippet } = $props();
  function onkey(e: KeyboardEvent) {
    if (e.key === 'Escape') open = false;
  }
</script>

<svelte:window onkeydown={onkey} />
{#if open}
  <div class="backdrop" role="presentation" onclick={() => (open = false)}></div>
  <div class="sheet" role="dialog" aria-modal="true" aria-label={title}>
    <header class="row">
      <h2>{title}</h2>
      <button type="button" class="x" aria-label={t('common.close')} onclick={() => (open = false)}>×</button>
    </header>
    {@render children()}
  </div>
{/if}

<style>
  .backdrop {
    position: fixed;
    inset: 0;
    background: rgba(27, 37, 64, 0.35);
    z-index: 40;
  }
  .sheet {
    position: fixed;
    inset-inline: 0;
    inset-block-end: 0;
    max-block-size: 85vh;
    overflow: auto;
    background: #fff;
    border-start-start-radius: var(--radius-lg);
    border-start-end-radius: var(--radius-lg);
    padding: var(--space-4);
    z-index: 41;
    max-inline-size: 720px;
    margin-inline: auto;
  }
  header {
    justify-content: space-between;
  }
  .x {
    min-inline-size: var(--touch);
    min-block-size: var(--touch);
    border: 0;
    background: var(--c-primary-50);
    border-radius: 50%;
    font-size: 1.4rem;
    cursor: pointer;
  }
</style>
