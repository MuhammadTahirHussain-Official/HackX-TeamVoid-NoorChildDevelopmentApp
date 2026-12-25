<script lang="ts">
  import { page } from '$app/state';
  import { t } from '$lib/i18n/i18n.svelte';
  import Icon from './Icon.svelte';
  import type { IconName } from './icons';
  const items: { href: string; key: string; icon: IconName }[] = [
    { href: '/today', key: 'nav.today', icon: 'today' },
    { href: '/child', key: 'nav.child', icon: 'child' },
    { href: '/plan', key: 'nav.plan', icon: 'plan' },
    { href: '/progress', key: 'nav.progress', icon: 'progress' },
    { href: '/assistant', key: 'nav.assistant', icon: 'assistant' },
    { href: '/family', key: 'nav.family', icon: 'family' },
    { href: '/resources', key: 'nav.resources', icon: 'resources' },
    { href: '/settings', key: 'nav.settings', icon: 'settings' }
  ];
</script>

<nav class="side glass" aria-label={t('nav.main')}>
  <a class="brand" href="/">{t('app.name')}</a>
  {#each items as it (it.href)}
    <a href={it.href} aria-current={page.url.pathname.startsWith(it.href) ? 'page' : undefined}>
      <Icon name={it.icon} /><span>{t(it.key)}</span>
    </a>
  {/each}
</nav>

<style>
  .side {
    display: none;
  }
  @media (min-width: 1024px) {
    .side {
      display: flex;
      flex-direction: column;
      gap: var(--space-1);
      position: fixed;
      inset-block: 0;
      inset-inline-start: 0;
      inline-size: 220px;
      padding: var(--space-4);
      border-inline-end: 1px solid var(--c-line);
    }
  }
  .brand {
    font-size: 1.5rem;
    font-weight: 800;
    color: var(--c-primary-700);
    text-decoration: none;
    margin-block-end: var(--space-4);
  }
  a:not(.brand) {
    display: flex;
    gap: var(--space-3);
    align-items: center;
    min-block-size: var(--touch);
    padding-inline: var(--space-3);
    border-radius: var(--radius-md);
    text-decoration: none;
    color: var(--c-text);
    font-weight: 600;
  }
  a[aria-current='page'] {
    background: var(--c-primary-50);
    color: var(--c-primary);
  }
</style>
