<script lang="ts">
  import { goto } from '$app/navigation';
  import { api } from '$lib/api/client';
  import { t, type Locale } from '$lib/i18n/i18n.svelte';
  import { logout, session } from '$lib/stores/session.svelte';
  import Button from '$components/Button.svelte';
  import Card from '$components/Card.svelte';
  import LanguageSwitcher from '$components/LanguageSwitcher.svelte';
  import HouseholdSettings from '$components/household/HouseholdSettings.svelte';
  import NotificationSettings from '$components/care/NotificationSettings.svelte';
  import { household } from '$lib/stores/household.svelte';

  async function saveLocale(l: Locale) {
    await api.PATCH('/api/v1/me', { body: { preferred_locale: l } });
  }
  async function signOut(all: boolean) {
    if (all) await api.POST('/api/v1/auth/logout-all');
    await logout(all);
    await goto('/login');
  }
</script>

<div class="page stack">
  <h1>{t('nav.settings')}</h1>
  <Card>
    <p><strong>{session.user?.display_name}</strong> · {session.user?.email}</p>
    {#if session.user && !session.user.email_verified}<p class="muted">{t('auth.verify.pending')}</p>{/if}
  </Card>
  <Card>
    <h2>{t('lang.switcher')}</h2>
    <LanguageSwitcher onchange={saveLocale} />
  </Card>
  <Card><NotificationSettings /></Card>
  {#if household.current && household.isGuardian}
    <Card><HouseholdSettings /></Card>
  {/if}
  <Card>
    <h2>{t('privacy.title')}</h2>
    <a href="/privacy">{t('privacy.open')}</a>
  </Card>
  <Card>
    <div class="row">
      <Button variant="ghost" onclick={() => signOut(false)}>{t('auth.logout')}</Button>
      <Button variant="danger" onclick={() => signOut(true)}>{t('auth.logoutAll')}</Button>
    </div>
  </Card>
</div>
