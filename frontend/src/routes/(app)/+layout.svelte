<script lang="ts">
  import type { Snippet } from 'svelte';
  import { onMount } from 'svelte';
  import { beforeNavigate, goto } from '$app/navigation';
  import { page } from '$app/state';
  import { t } from '$lib/i18n/i18n.svelte';
  import { rememberMe, restoreSession, session } from '$lib/stores/session.svelte';
  import { household, loadHousehold } from '$lib/stores/household.svelte';
  import { nextSetupStep } from '$lib/setup';
  import BottomNav from '$components/BottomNav.svelte';
  import SideNav from '$components/SideNav.svelte';
  import Card from '$components/Card.svelte';
  import Button from '$components/Button.svelte';
  import Icon from '$components/Icon.svelte';
  import ReminderBar from '$components/care/ReminderBar.svelte';
  import { canSpeak, silence, speak, voice } from '$lib/speech.svelte';
  import { simpleView } from '$lib/simple';
  let { children }: { children: Snippet } = $props();

  /** Pages that work without a household (§17.1: the household is created during onboarding). */
  const FREE = ['/onboarding', '/settings'];
  let article = $state<HTMLElement>();
  let reading = $state(false);
  let placing = $state(true);
  function readPage() {
    reading = !reading;
    if (reading) void speak(article?.innerText ?? '', { done: () => (reading = false) });
    else silence();
  }
  beforeNavigate(() => {
    reading = false;
    silence();
    voice.missing = false;
  });
  const free = $derived(FREE.some((p) => page.url.pathname.startsWith(p)));

  onMount(async () => {
    if (!(await restoreSession())) {
      await goto(`/login?next=${encodeURIComponent(page.url.pathname + page.url.search)}`, {
        replaceState: true
      });
      return;
    }
    const h = await loadHousehold().catch(() => household.current); // offline: the saved one
    await rememberMe();
    if (!h && !household.accessEnded && !free) await goto('/onboarding', { replaceState: true });
    // Signing in or opening the app goes on with the first unfinished setup step, if there is one.
    if (h && page.url.pathname === '/today') {
      const step = await nextSetupStep();
      if (step) await goto(step, { replaceState: true });
    }
    // Helpers start in the simple view; they can leave it, and the choice stays on this phone.
    if (h && !household.isGuardian && page.url.pathname === '/today' && simpleView())
      await goto('/simple', { replaceState: true });
    placing = false;
  });
</script>

{#if session.user && household.loaded && !(placing && page.url.pathname === '/today')}
  <SideNav />
  <main class="app-main">
    {#if canSpeak()}
      <button
        type="button"
        class="read"
        aria-label={t('readAloud.label')}
        aria-pressed={reading}
        onclick={readPage}
      >
        <Icon name="speaker" />
      </button>
    {/if}
    {#if household.current}<ReminderBar />{/if}
    {#if voice.missing}<p class="novoice" role="alert">{t('readAloud.noVoice')}</p>{/if}
    {#if !household.current && household.accessEnded && !free}
      <section class="page stack" data-testid="access-ended">
        <Card>
          <h1>{t('household.ended.title')}</h1>
          <p>{t('household.ended.body')}</p>
          <Button href="/onboarding" variant="primary">{t('household.ended.start')}</Button>
        </Card>
      </section>
    {:else}
      <div bind:this={article}>{@render children()}</div>
    {/if}
  </main>
  <BottomNav />
{:else}
  <p class="page muted" aria-busy="true">{t('common.loading')}</p>
{/if}

<style>
  .novoice {
    margin: var(--space-3) var(--space-4) 0;
    padding: var(--space-3) var(--space-4);
    border-radius: var(--radius-lg);
    background: #fff4d6;
  }
  .read {
    float: inline-end;
    margin: var(--space-4) var(--space-4) 0;
    inline-size: var(--touch);
    block-size: var(--touch);
    border: 0;
    border-radius: 50%;
    background: var(--c-primary-50);
    color: var(--c-primary);
    display: grid;
    place-items: center;
    cursor: pointer;
  }
  .read[aria-pressed='true'] {
    background: var(--c-primary);
    color: #fff;
  }
  @media (min-width: 1024px) {
    .app-main {
      margin-inline-start: 220px;
    }
  }
</style>
