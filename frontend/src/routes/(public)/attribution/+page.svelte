<script lang="ts">
  import { onMount } from 'svelte';
  import { rest } from '$lib/care.svelte';
  import { t } from '$lib/i18n/i18n.svelte';
  import Card from '$components/Card.svelte';
  let milestones = $state('');
  onMount(async () => {
    milestones = (await rest<{ milestones: string }>('GET', '/attribution')).data?.milestones ?? '';
  });
</script>

<main class="page stack">
  <h1>{t('landing.footer.attribution')}</h1>
  <Card><p dir="ltr">{milestones}</p></Card>
  <Card><p dir="ltr">Noto Nastaliq Urdu: SIL Open Font License 1.1.</p></Card>
  <Card><p dir="ltr">Icons: redrawn in the style of Lucide (ISC licence).</p></Card>
</main>
