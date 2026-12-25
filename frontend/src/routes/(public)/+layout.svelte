<script lang="ts">
  import type { Snippet } from 'svelte';
  import { t } from '$lib/i18n/i18n.svelte';
  import LanguageSwitcher from '$components/LanguageSwitcher.svelte';
  let { children }: { children: Snippet } = $props();
</script>

<header class="top">
  <a class="brand" href="/" aria-label={t('app.name')}>
    <svg viewBox="0 0 64 64" width="32" height="32" aria-hidden="true">
      <circle cx="24" cy="16" r="9" fill="#1E56C8" /><circle cx="42" cy="20" r="7" fill="#F5BE2B" /><path
        d="M8 52c4-18 28-22 32-6 4-12 16-10 18 6"
        fill="none"
        stroke="#1E56C8"
        stroke-width="7"
        stroke-linecap="round"
      />
    </svg>
    <span>{t('app.name')}</span>
  </a>
  <LanguageSwitcher />
</header>
{@render children()}
<footer class="foot">
  <a href="/#about">{t('landing.footer.about')}</a>
  <a href="/privacy-notice">{t('landing.footer.privacy')}</a>
  <a href="/attribution">{t('landing.footer.attribution')}</a>
  <a href="/#contact">{t('landing.footer.contact')}</a>
</footer>

<style>
  .top {
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: var(--space-3);
    padding: var(--space-3) var(--space-4);
    max-inline-size: 1100px;
    margin-inline: auto;
    flex-wrap: wrap;
  }
  .brand {
    display: inline-flex;
    gap: var(--space-2);
    align-items: center;
    font-weight: 800;
    font-size: 1.4rem;
    color: var(--c-primary-700);
    text-decoration: none;
  }
  .foot {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-4);
    justify-content: center;
    padding: var(--space-5) var(--space-4);
    font-size: 0.9rem;
  }
</style>
