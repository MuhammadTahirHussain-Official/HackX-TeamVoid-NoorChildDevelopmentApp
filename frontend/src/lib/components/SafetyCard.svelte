<script lang="ts">
  /**
   * App-rendered safety/referral/crisis card (D-25, AR-08). Text always comes from approved templates
   * (content/templates/cards), never from the LLM. Distinct border + icon so it cannot look like AI text.
   */
  import type { Snippet } from 'svelte';
  import Icon from './Icon.svelte';
  import SampleBadge from './SampleBadge.svelte';
  let {
    variant = 'info',
    title,
    body,
    reviewStatus = 'sample_unapproved',
    actions
  }: {
    variant?: 'info' | 'routine' | 'prompt' | 'urgent' | 'crisis';
    title: string;
    body: string;
    reviewStatus?: string;
    actions?: Snippet;
  } = $props();
  const role = $derived(variant === 'urgent' || variant === 'crisis' ? 'alert' : 'note');
</script>

<article class="safety {variant}" {role} data-testid="safety-card" data-variant={variant}>
  <div class="head">
    <Icon name={variant === 'info' || variant === 'routine' ? 'info' : 'alert'} />
    <h3>{title}</h3>
  </div>
  <p>{body}</p>
  {#if actions}<div class="actions">{@render actions()}</div>{/if}
  <SampleBadge status={reviewStatus} />
</article>

<style>
  .safety {
    border-radius: var(--radius-lg);
    border: 3px solid var(--edge);
    border-inline-start-width: 10px;
    background: var(--fill);
    padding: var(--space-4);
    --edge: var(--c-primary);
    --fill: #f3f7ff;
  }
  .routine {
    --edge: var(--c-success);
    --fill: #f1faf4;
  }
  .prompt {
    --edge: var(--c-warn);
    --fill: #fff7ec;
  }
  .urgent,
  .crisis {
    --edge: var(--c-urgent);
    --fill: #fff2f2;
  }
  .head {
    display: flex;
    gap: var(--space-2);
    align-items: center;
    color: var(--edge);
  }
  h3 {
    margin: 0;
    color: var(--c-text);
  }
  .actions {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
    margin-block: var(--space-3);
  }
</style>
