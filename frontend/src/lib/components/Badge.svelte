<script lang="ts">
  import type { Snippet } from 'svelte';
  let {
    tone = 'info',
    children
  }: { tone?: 'info' | 'success' | 'warn' | 'urgent' | 'muted'; children: Snippet } = $props();
</script>

<span class="badge {tone}">{@render children()}</span>

<style>
  .badge {
    display: inline-block;
    font-size: 0.78rem;
    font-weight: 700;
    padding: 2px 10px;
    border-radius: 999px;
  }
  .info {
    background: var(--c-primary-50);
    color: var(--c-primary-700);
  }
  .success {
    background: #e3f5ea;
    color: #1d6b3d;
  }
  .warn {
    background: #fff1de;
    color: #8a4c00;
  }
  .urgent {
    background: #fde7e7;
    color: #8e1b1b;
  }
  .muted {
    background: #eef0f5;
    color: var(--c-muted);
  }
</style>
