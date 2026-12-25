<script lang="ts">
  import type { Component } from 'svelte';
  import { createRawSnippet } from 'svelte';
  let {
    component,
    text = 'child',
    cprops = {}
  }: {
    component: Component<Record<string, unknown>>;
    text?: string;
    cprops?: Record<string, unknown>;
  } = $props();
  const children = createRawSnippet(() => ({ render: () => `<span>${text}</span>` }));
  const Comp = $derived(component);
</script>

<Comp {...cprops} {children} />
