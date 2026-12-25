<script lang="ts">
  import '../app.css';
  import type { Snippet } from 'svelte';
  import { page } from '$app/state';
  import { i18n } from '$lib/i18n/i18n.svelte';
  import LanguageGate from '$components/LanguageGate.svelte';
  import OfflineBanner from '$components/OfflineBanner.svelte';
  import Toast from '$components/Toast.svelte';
  let { children }: { children: Snippet } = $props();
  const needsGate = $derived(!i18n.chosen && !page.url.pathname.startsWith('/dev'));
</script>

<OfflineBanner />
{#if needsGate}
  <LanguageGate />
{:else}
  {@render children()}
{/if}
<Toast />
