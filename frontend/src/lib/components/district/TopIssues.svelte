<script lang="ts">
  /** The three needs parents chose most, and what each can mean at home. Numbers are measured; the words are fixed. */
  import SampleBadge from '$lib/components/SampleBadge.svelte';
  import { t } from '$lib/i18n/i18n.svelte';
  import { topNeeds, type Cell } from '$lib/district';
  let { needs }: { needs: Cell[] } = $props();
  const top = $derived(topNeeds(needs));
</script>

<section data-testid="top-issues">
  <h2>{t('district.issues')}</h2>
  {#if top.length}
    <ol>
      {#each top as c, i (c.key)}
        <li>
          <h3><span class="rank" aria-hidden="true">{i + 1}</span>{t(`district.need.${c.key}`)}</h3>
          <p class="share">{t('district.issues.share', { pct: `${c.at_least ? '≥ ' : ''}${c.pct}` })}</p>
          <p><strong>{t('district.issues.child')}</strong> {t(`district.issue.${c.key}.child`)}</p>
          <p><strong>{t('district.issues.parent')}</strong> {t(`district.issue.${c.key}.parent`)}</p>
        </li>
      {/each}
    </ol>
    <p class="note">{t('district.issues.how')}</p>
    <SampleBadge />
  {:else}<p>{t('district.issues.none')}</p>{/if}
</section>

<style>
  section {
    display: grid;
    gap: var(--space-4);
    justify-items: start;
    padding: var(--space-5);
    border: 1px solid var(--c-line);
    border-radius: 12px;
    background: #fff;
  }
  h2,
  h3,
  p {
    margin: 0;
  }
  ol {
    inline-size: 100%;
    display: grid;
    gap: var(--space-5);
    grid-template-columns: repeat(auto-fit, minmax(min(100%, 260px), 1fr));
    margin: 0;
    padding: 0;
    list-style: none;
  }
  li {
    display: grid;
    gap: var(--space-2);
    align-content: start;
    break-inside: avoid;
  }
  h3 {
    display: flex;
    gap: var(--space-2);
    align-items: center;
    font-size: 1.1rem;
  }
  .rank {
    display: grid;
    flex: none;
    place-items: center;
    inline-size: 2rem;
    block-size: 2rem;
    border-radius: 50%;
    color: var(--c-primary);
    background: var(--c-primary-50);
  }
  .share {
    font-weight: 600;
  }
  .note {
    color: var(--c-muted);
    font-size: 0.85rem;
  }
</style>
