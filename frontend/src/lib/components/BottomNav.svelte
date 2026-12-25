<script lang="ts">
  import { page } from '$app/state';
  import { t } from '$lib/i18n/i18n.svelte';
  import Icon from './Icon.svelte';
  import type { IconName } from './icons';
  const items: { href: string; key: string; icon: IconName }[] = [
    { href: '/today', key: 'nav.today', icon: 'today' },
    { href: '/plan', key: 'nav.plan', icon: 'plan' },
    { href: '/assistant', key: 'nav.assistant', icon: 'assistant' },
    { href: '/progress', key: 'nav.progress', icon: 'progress' },
    { href: '/family', key: 'nav.family', icon: 'family' }
  ];
</script>

<nav class="bottom glass" aria-label={t('nav.main')}>
  {#each items as it (it.href)}
    <a href={it.href} aria-current={page.url.pathname.startsWith(it.href) ? 'page' : undefined}>
      <Icon name={it.icon} />
      <span>{t(it.key)}</span>
    </a>
  {/each}
</nav>

<style>
  .bottom {
    position: fixed;
    inset-inline: 0;
    inset-block-end: 0;
    display: grid;
    grid-template-columns: repeat(5, 1fr);
    border-block-start: 1px solid var(--c-line);
    padding-block-end: env(safe-area-inset-bottom);
    z-index: 20;
  }
  a {
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    min-block-size: 60px;
    text-decoration: none;
    color: var(--c-muted);
    font-size: 0.75rem;
    font-weight: 600;
  }
  a :global(svg) {
    box-sizing: content-box;
    padding: 3px 16px;
    border-radius: 999px;
  }
  a[aria-current='page'] {
    color: var(--c-primary-700);
  }
  a[aria-current='page'] :global(svg) {
    background: #dbe7fd;
  }
  @media (min-width: 1024px) {
    .bottom {
      display: none;
    }
  }
</style>
