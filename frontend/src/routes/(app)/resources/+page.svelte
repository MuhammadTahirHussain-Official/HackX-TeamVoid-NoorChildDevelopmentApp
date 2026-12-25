<script lang="ts">
  import { onMount } from 'svelte';
  import { library, loadChild, named, type Activity } from '$lib/care.svelte';
  import { t } from '$lib/i18n/i18n.svelte';
  import Card from '$components/Card.svelte';
  import EmptyState from '$components/EmptyState.svelte';
  import SampleBadge from '$components/SampleBadge.svelte';
  import DomainChip from '$components/care/DomainChip.svelte';

  const DOMAINS = ['ENG', 'COM', 'PLY', 'DLS', 'REG', 'RDG', 'OUT'];
  let items = $state<Activity[]>([]);
  let months = $state<number | null>(null);
  let loading = $state(true);
  let domain = $state('');
  let calm = $state(false);
  let nothing = $state(false);
  let fits = $state(true);
  const shown = $derived(
    items.filter(
      (a) =>
        (!domain || a.domain === domain || a.also.includes(domain)) &&
        (!calm || a.calm === 1) &&
        (!nothing || a.no_materials) &&
        (!fits || months === null || (a.age[0] <= months && months <= a.age[1]))
    )
  );
  onMount(async () => {
    const [lib, child] = await Promise.all([library(), loadChild()]);
    items = lib?.items ?? [];
    months = child?.age_months ?? null;
    loading = false;
  });
</script>

<div class="page stack" data-testid="resources">
  <h1>{t('resources.title')}</h1>
  <p class="row">
    <a href="/support">{t('support.title')}</a> · <a href="/urgent-signs">{t('safety.urgent.title')}</a> ·
    <a href="/attribution">{t('landing.footer.attribution')}</a>
  </p>
  <Card>
    <label for="domain">{t('resources.domain')}</label>
    <select id="domain" bind:value={domain}>
      <option value="">{t('resources.all')}</option>
      {#each DOMAINS as d (d)}<option value={d}>{t(`domain.${d}`)}</option>{/each}
    </select>
    <div class="row">
      <label><input type="checkbox" bind:checked={calm} /> {t('resources.calm')}</label>
      <label><input type="checkbox" bind:checked={nothing} /> {t('resources.nothing')}</label>
      {#if months !== null}<label>
          <input type="checkbox" bind:checked={fits} />
          {t('resources.age')}
        </label>{/if}
    </div>
  </Card>
  {#if loading}<p aria-busy="true">{t('common.loading')}</p>{/if}
  {#each shown as a (a.id)}
    <a class="item glass" href="/activity/{a.id}" data-testid="activity-item">
      <strong>{named(a.title)}</strong>
      <span class="row">
        <DomainChip code={a.domain} />
        <small class="muted">
          {t('common.minutes', { n: a.minutes[0] })} · {t('activity.level', { n: a.level })}
        </small>
        <SampleBadge status={a.sample ? 'sample_unapproved' : 'approved'} />
      </span>
    </a>
  {:else}
    {#if !loading}<EmptyState />{/if}
  {/each}
</div>

<style>
  .item {
    display: grid;
    gap: var(--space-2);
    padding: var(--space-4);
    border-radius: var(--radius-md);
    box-shadow: var(--shadow-card);
    text-decoration: none;
    color: var(--c-text);
  }
</style>
