<script lang="ts">
  /** "Child not responding?" — fixed, approved steps (D-26); the assistant is only offered afterwards. */
  import { library, named, type Branch } from '$lib/care.svelte';
  import { t } from '$lib/i18n/i18n.svelte';
  import Button from '$components/Button.svelte';
  import Sheet from '$components/Sheet.svelte';
  import SampleBadge from '$components/SampleBadge.svelte';
  let { open = $bindable(false), activity }: { open?: boolean; activity?: string } = $props();
  let branches = $state<Branch[]>([]);
  let chosen = $state<Branch | null>(null);
  $effect(() => {
    if (!open) return;
    chosen = null;
    void library().then((l) => (branches = l?.not_responding ?? []));
  });
</script>

<Sheet bind:open title={t('stuck.title')}>
  <div class="stack">
    {#if chosen}
      <h3>{chosen.label}</h3>
      {#each chosen.tips as tip (tip)}<p class="tip">{named(tip)}</p>{/each}
      <p>{t('stuck.fine')}</p>
      <SampleBadge />
      <div class="row">
        <Button variant="ghost" onclick={() => (chosen = null)}>{t('common.back')}</Button>
        <Button variant="ghost" href="/assistant?topic=stuck{activity ? `&activity=${activity}` : ''}">
          {t('stuck.ask')}
        </Button>
      </div>
    {:else}
      <p>{t('stuck.what')}</p>
      {#each branches as b (b.code)}
        <Button variant="ghost" block onclick={() => (chosen = b)}>{b.label}</Button>
      {:else}<p class="muted">{t('common.loading')}</p>{/each}
    {/if}
  </div>
</Sheet>

<style>
  .tip {
    font-size: 1.1rem;
  }
</style>
