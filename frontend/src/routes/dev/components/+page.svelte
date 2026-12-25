<script lang="ts">
  import { t } from '$lib/i18n/i18n.svelte';
  import Avatar from '$components/Avatar.svelte';
  import AvatarStack from '$components/AvatarStack.svelte';
  import Badge from '$components/Badge.svelte';
  import Button from '$components/Button.svelte';
  import Card from '$components/Card.svelte';
  import Chip from '$components/Chip.svelte';
  import EmptyState from '$components/EmptyState.svelte';
  import LanguageSwitcher from '$components/LanguageSwitcher.svelte';
  import ProgressBar from '$components/ProgressBar.svelte';
  import ReadAloudButton from '$components/ReadAloudButton.svelte';
  import SafetyCard from '$components/SafetyCard.svelte';
  import SampleBadge from '$components/SampleBadge.svelte';
  import Sheet from '$components/Sheet.svelte';
  import { toasts } from '$lib/stores/toast.svelte';
  let sheetOpen = $state(false);
  const domains = [
    'communication',
    'play',
    'social',
    'motor',
    'self_care',
    'regulation',
    'routines'
  ] as const;
</script>

<main class="page stack" data-testid="dev-components">
  <div class="row" style="justify-content: space-between">
    <h1>{t('dev.components.title')}</h1>
    <LanguageSwitcher />
  </div>
  <p class="muted">{t('dev.components.intro')}</p>
  <Card>
    <div class="row">
      <Button>{t('common.continue')}</Button>
      <Button variant="accent">{t('common.start')}</Button>
      <Button variant="ghost">{t('common.back')}</Button>
      <Button variant="danger">{t('common.cancel')}</Button>
      <Button disabled>{t('common.loading')}</Button>
    </div>
  </Card>
  <Card>
    <div class="row">
      {#each domains as d (d)}<Chip domain={d} />{/each}
    </div>
  </Card>
  <Card>
    <div class="row">
      <Avatar name="Ayesha" /><Avatar name="Ali" avatar="kite" size={56} />
      <AvatarStack people={[{ name: 'Ayesha' }, { name: 'Ahmed' }, { name: 'Dadi' }]} />
      <Badge>{t('nav.today')}</Badge><Badge tone="success">{t('common.done')}</Badge><Badge tone="warn">
        {t('nav.plan')}
      </Badge>
      <SampleBadge />
      <ReadAloudButton />
    </div>
    <ProgressBar value={4} max={7} />
    <p>{t('common.minutes', { n: 1 })} · {t('common.minutes', { n: 15 })}</p>
  </Card>
  <SafetyCard variant="info" title={t('safety.urgent.title')} body={t('safety.disclaimer')} />
  <SafetyCard variant="prompt" title={t('safety.urgent.title')} body={t('safety.disclaimer')} />
  <SafetyCard variant="urgent" title={t('safety.urgent.title')} body={t('safety.disclaimer')} />
  <div class="row">
    <Button variant="ghost" onclick={() => (sheetOpen = true)}>Sheet</Button>
    <Button variant="ghost" onclick={() => toasts.show(t('toast.saved'))}>Toast</Button>
  </div>
  <EmptyState />
  <Sheet bind:open={sheetOpen} title={t('nav.settings')}><p>{t('common.comingSoon')}</p></Sheet>
</main>
