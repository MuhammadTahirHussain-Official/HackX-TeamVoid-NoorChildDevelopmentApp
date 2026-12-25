<script lang="ts">
  import { t } from '$lib/i18n/i18n.svelte';
  import { inviteShareText, whatsappHref } from '$lib/stores/household.svelte';
  import Button from '$components/Button.svelte';
  import { toasts } from '$lib/stores/toast.svelte';

  let { code, expiresAt }: { code: string; expiresAt: string } = $props();
  const origin = typeof location !== 'undefined' ? location.origin : '';
  const link = $derived(`${origin}/join?code=${code}`);
  const text = $derived(inviteShareText(t('invite.shareIntro'), code, origin));
  const canShare = typeof navigator !== 'undefined' && 'share' in navigator;
  const expiry = $derived(new Date(expiresAt).toLocaleDateString());

  async function copy() {
    try {
      await navigator.clipboard.writeText(link);
      toasts.show(t('invite.copied'));
    } catch {
      toasts.show(t('invite.copyFailed'), 'error');
    }
  }

  async function share() {
    try {
      await navigator.share({ text });
    } catch {
      /* user closed the share sheet */
    }
  }
</script>

<div class="stack" data-testid="invite-share">
  <p>{t('invite.codeLabel')}</p>
  <p class="code" data-testid="invite-code" dir="ltr">{code}</p>
  <p class="muted">{t('invite.expires', { date: expiry })}</p>
  {#if canShare}<Button variant="accent" block onclick={share}>{t('invite.share')}</Button>{/if}
  <Button variant="primary" block onclick={copy}>{t('invite.copyLink')}</Button>
  <a class="btn-like" href={whatsappHref(text)} target="_blank" rel="noopener noreferrer">
    {t('invite.whatsapp')}
  </a>
  <p class="muted small">{t('invite.privacyNote')}</p>
</div>

<style>
  .code {
    font-size: 1.8rem;
    letter-spacing: 0.2em;
    font-weight: 700;
    text-align: center;
    margin: 0;
    font-family: ui-monospace, monospace;
  }
  .btn-like {
    display: block;
    text-align: center;
    padding: var(--space-3);
    min-block-size: var(--touch);
    border-radius: var(--radius-md);
    border: 1px solid var(--c-primary);
    color: var(--c-primary);
    text-decoration: none;
  }
  .small {
    font-size: 0.85rem;
  }
</style>
