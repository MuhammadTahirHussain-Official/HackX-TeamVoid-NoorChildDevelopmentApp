<script lang="ts">
  import { t } from '$lib/i18n/i18n.svelte';
  let { value, max = 100, label }: { value: number; max?: number; label?: string } = $props();
  const pct = $derived(max > 0 ? Math.min(100, Math.max(0, (value / max) * 100)) : 0);
</script>

<div
  class="bar"
  role="progressbar"
  aria-valuemin={0}
  aria-valuemax={max}
  aria-valuenow={value}
  aria-label={label ?? t('progress.label', { done: value, total: max })}
>
  <span style:inline-size="{pct}%"></span>
</div>

<style>
  .bar {
    block-size: 10px;
    border-radius: 999px;
    background: var(--c-primary-50);
    overflow: hidden;
  }
  span {
    display: block;
    block-size: 100%;
    background: var(--c-primary);
    border-radius: 999px;
  }
</style>
