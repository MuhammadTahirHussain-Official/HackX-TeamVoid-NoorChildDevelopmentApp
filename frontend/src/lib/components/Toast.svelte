<script lang="ts">
  import { toasts } from '$lib/stores/toast.svelte';
</script>

<div class="toasts" aria-live="polite" role="status">
  {#each toasts.items as item (item.id)}
    <div class="toast {item.tone}">{item.text}</div>
  {/each}
</div>

<style>
  .toasts {
    position: fixed;
    inset-block-end: 80px;
    inset-inline: 0;
    display: grid;
    justify-items: center;
    gap: var(--space-2);
    z-index: 60;
    pointer-events: none;
  }
  .toast {
    background: var(--c-text);
    color: #fff;
    padding: var(--space-2) var(--space-4);
    border-radius: 999px;
    box-shadow: var(--shadow-card);
  }
  .error {
    background: var(--c-urgent);
  }
</style>
