<script lang="ts">
  import type { Snippet } from 'svelte';
  import { memberName, named, type Slot } from '$lib/care.svelte';
  import { t } from '$lib/i18n/i18n.svelte';
  import AvatarStack from '$components/AvatarStack.svelte';
  import Badge from '$components/Badge.svelte';
  import DomainChip from './DomainChip.svelte';
  let { slot, children }: { slot: Slot; children?: Snippet } = $props();
  const names = $derived(slot.members.map(memberName));
</script>

<article
  class="slot glass"
  class:done={slot.status !== 'planned'}
  data-testid="slot"
  data-status={slot.status}
>
  <div class="when">
    <bdi>{slot.start}</bdi>
    {#if slot.minutes}<small>{t('common.minutes', { n: slot.minutes })}</small>{/if}
  </div>
  <div class="what">
    {#if slot.full}
      <strong>{named(slot.title)}</strong>
      {#if slot.text}<p>{named(slot.text)}</p>{/if}
    {:else}
      <strong>{t('plan.otherBusy', { name: names.join(', ') })}</strong>
    {/if}
    <div class="row">
      {#if slot.domain}<DomainChip code={slot.domain} />{/if}
      <AvatarStack people={names.map((name) => ({ name }))} />
      <small>{names.length > 1 ? t('plan.together') : names[0]}</small>
      {#if slot.status !== 'planned'}<Badge tone={slot.status === 'skipped' ? 'muted' : 'success'}>
          {t(`slot.${slot.status}`)}
        </Badge>{/if}
    </div>
    {#if children}<div class="row act">{@render children()}</div>{/if}
  </div>
</article>

<style>
  .slot {
    display: grid;
    grid-template-columns: 56px 1fr;
    gap: var(--space-3);
    padding: var(--space-3) var(--space-4);
    border: 1px solid var(--c-line);
    border-radius: var(--radius-lg);
  }
  .done {
    box-shadow: none;
    opacity: 0.8;
  }
  .when {
    font-weight: 800;
    color: var(--c-text);
  }
  small {
    display: block;
    font-weight: 400;
    color: var(--c-muted);
  }
  p {
    margin-block: var(--space-1);
  }
  .act {
    margin-block-start: var(--space-2);
  }
</style>
