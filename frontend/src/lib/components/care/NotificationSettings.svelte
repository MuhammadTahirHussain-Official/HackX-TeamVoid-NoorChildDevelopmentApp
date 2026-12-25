<script lang="ts">
  /** Reminders on this phone, by email, and quiet hours. The inbox always works (§8.13). */
  import { onMount } from 'svelte';
  import { rest } from '$lib/care.svelte';
  import { t } from '$lib/i18n/i18n.svelte';
  import Button from '$components/Button.svelte';

  interface Prefs {
    push: boolean;
    email: boolean;
    activity_reminders: boolean;
    nudges: boolean;
    quiet_start: string;
    quiet_end: string;
    daily_cap: number;
  }
  const BOXES = ['email', 'activity_reminders', 'nudges'] as const;
  let p = $state<Prefs | null>(null);
  let pushKey = $state<string | null>(null);
  let onPhone = $state(false);
  let msg = $state('');
  const canPush = typeof window !== 'undefined' && 'PushManager' in window && 'serviceWorker' in navigator;

  onMount(async () => {
    const r = await rest<Prefs & { push_key: string | null }>('GET', '/me/notification-preferences');
    if (r.data) ({ push_key: pushKey, ...p } = r.data);
    const reg = canPush ? await navigator.serviceWorker.getRegistration() : undefined;
    onPhone = !!(await reg?.pushManager.getSubscription());
  });
  async function save() {
    const r = await rest('PUT', '/me/notification-preferences', p);
    msg = r.error ?? t('common.saved');
  }
  async function phone() {
    msg = '';
    try {
      const reg = await navigator.serviceWorker.ready;
      const old = await reg.pushManager.getSubscription();
      if (onPhone) {
        await old?.unsubscribe();
        await rest('DELETE', '/me/push-subscriptions');
        onPhone = false;
        return;
      }
      await old?.unsubscribe();
      const sub = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: pushKey! });
      const r = await rest('POST', '/me/push-subscriptions', { endpoint: sub.endpoint });
      onPhone = !r.error;
      msg = r.error ?? '';
    } catch {
      msg = t('notify.blocked');
    }
  }
</script>

<h2>{t('notify.title')}</h2>
{#if p}
  <div class="stack">
    {#if canPush && pushKey}
      <Button variant="ghost" onclick={phone}>{t(onPhone ? 'notify.phoneOff' : 'notify.phoneOn')}</Button>
    {/if}
    {#each BOXES as b (b)}
      <label class="box"><input type="checkbox" bind:checked={p[b]} /> {t(`notify.${b}`)}</label>
    {/each}
    <p class="box">
      <label>{t('notify.quietFrom')} <input type="time" bind:value={p.quiet_start} /></label>
      <label>{t('notify.quietTo')} <input type="time" bind:value={p.quiet_end} /></label>
    </p>
    <Button onclick={save}>{t('common.save')}</Button>
    {#if msg}<p role="status">{msg}</p>{/if}
  </div>
{/if}

<style>
  .box {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-3);
    align-items: center;
    min-block-size: var(--touch);
    margin: 0;
  }
  input[type='checkbox'] {
    inline-size: 24px;
    block-size: 24px;
  }
</style>
