<script lang="ts">
  /** Open referral cards and verified services only; unverified entries never reach the app (§14.3). */
  import { onMount } from 'svelte';
  import { loadChild, rest, type CareCard } from '$lib/care.svelte';
  import { t } from '$lib/i18n/i18n.svelte';
  import { household } from '$lib/stores/household.svelte';
  import Card from '$components/Card.svelte';
  import EmptyState from '$components/EmptyState.svelte';
  import ReferralCard from '$components/care/ReferralCard.svelte';

  interface Service {
    name: string;
    type?: string;
    city?: string;
    phone?: string;
  }
  let services = $state<Service[]>([]);
  let cards = $state<CareCard[]>([]);
  let loading = $state(true);
  async function load() {
    const child = household.isGuardian ? await loadChild() : null;
    const [s, c] = await Promise.all([
      rest<Service[]>('GET', '/referral-directory'),
      child ? rest<CareCard[]>('GET', `/children/${child.id}/referral-events`) : null
    ]);
    services = s.data ?? [];
    cards = c?.data ?? [];
    loading = false;
  }
  onMount(load);
</script>

<div class="page stack">
  <h1>{t('support.title')}</h1>
  <p>{t('support.intro')}</p>
  {#each cards as card (card.event_id)}<ReferralCard {card} onchange={load} />{/each}
  {#each services as s (s.name)}
    <Card>
      <strong>{s.name}</strong>
      <p class="muted">{s.city ?? ''}</p>
      {#if s.phone}<a href="tel:{s.phone}"><bdi>{s.phone}</bdi></a>{/if}
    </Card>
  {:else}
    {#if !loading}<EmptyState title={t('support.none')} />{/if}
  {/each}
  <a href="/urgent-signs">{t('safety.urgent.title')}</a>
</div>
