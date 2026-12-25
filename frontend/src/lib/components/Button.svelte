<script lang="ts">
  import type { Snippet } from 'svelte';
  import type { HTMLButtonAttributes } from 'svelte/elements';

  interface Props extends HTMLButtonAttributes {
    variant?: 'primary' | 'accent' | 'ghost' | 'danger';
    href?: string;
    block?: boolean;
    'data-testid'?: string;
    children: Snippet;
  }
  let { variant = 'primary', href, block = false, children, type = 'button', ...rest }: Props = $props();
</script>

{#if href}
  <a class="btn {variant}" class:block {href} data-testid={rest['data-testid']}>{@render children()}</a>
{:else}
  <button class="btn {variant}" class:block {type} {...rest}>{@render children()}</button>
{/if}

<style>
  .btn {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: var(--space-2);
    min-block-size: var(--touch);
    padding-inline: var(--space-5);
    border-radius: 999px;
    border: 2px solid transparent;
    font-weight: 650;
    text-decoration: none;
    cursor: pointer;
    transition: transform 0.1s ease;
  }
  .btn:active {
    transform: scale(0.98);
  }
  .btn:disabled {
    opacity: 0.55;
    cursor: not-allowed;
  }
  .block {
    inline-size: 100%;
  }
  .primary {
    background: var(--c-primary);
    color: #fff;
  }
  .primary:hover {
    background: var(--c-primary-700);
  }
  .accent {
    background: var(--c-accent);
    color: var(--c-text);
  }
  .ghost {
    background: var(--c-primary-50);
    color: var(--c-primary-700);
  }
  .ghost:hover {
    background: #dbe7fd;
  }
  .danger {
    background: #fde7e7;
    color: #8e1b1b;
  }
</style>
