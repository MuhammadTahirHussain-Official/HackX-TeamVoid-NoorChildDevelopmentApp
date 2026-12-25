<script lang="ts">
  import type { Snippet } from 'svelte';
  import { t } from '$lib/i18n/i18n.svelte';
  let { title, children }: { title?: string; children?: Snippet } = $props();
</script>

<div class="empty">
  <svg viewBox="0 0 64 64" width="56" height="56" aria-hidden="true">
    <circle cx="32" cy="32" r="28" fill="var(--c-primary-50)" /><path
      d="M20 38c4 5 20 5 24 0"
      stroke="var(--c-primary)"
      stroke-width="3"
      fill="none"
      stroke-linecap="round"
    /><circle cx="24" cy="27" r="3" fill="var(--c-primary)" /><circle
      cx="40"
      cy="27"
      r="3"
      fill="var(--c-primary)"
    />
  </svg>
  <p class="title">{title ?? t('empty.title')}</p>
  {#if children}<div class="muted">{@render children()}</div>{/if}
</div>

<style>
  .empty {
    text-align: center;
    padding: var(--space-5);
  }
  .title {
    font-weight: 700;
    margin-block: var(--space-2);
  }
</style>
