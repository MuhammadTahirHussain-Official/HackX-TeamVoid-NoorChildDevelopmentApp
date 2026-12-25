<script lang="ts">
  import type { HTMLInputAttributes } from 'svelte/elements';
  interface Props extends HTMLInputAttributes {
    label: string;
    value?: string;
    error?: string | null;
    hint?: string | null;
  }
  let { label, value = $bindable(''), error = null, hint = null, id, ...rest }: Props = $props();
  const uid = $props.id();
  const fid = $derived(id ?? `f-${uid}`);
</script>

<div class="field">
  <label for={fid}>{label}</label>
  <input
    id={fid}
    bind:value
    aria-invalid={error ? 'true' : undefined}
    aria-describedby={error ? `${fid}-err` : hint ? `${fid}-hint` : undefined}
    {...rest}
  />
  {#if error}<p class="err" id="{fid}-err" role="alert">{error}</p>
  {:else if hint}<p class="hint muted" id="{fid}-hint">{hint}</p>{/if}
</div>

<style>
  .field {
    display: grid;
    gap: var(--space-1);
  }
  input {
    inline-size: 100%;
  }
  .err {
    color: var(--c-urgent);
    margin: 0;
    font-size: 0.9rem;
  }
  .hint {
    margin: 0;
    font-size: 0.85rem;
  }
</style>
