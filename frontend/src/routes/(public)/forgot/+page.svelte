<script lang="ts">
  import { api } from '$lib/api/client';
  import { t } from '$lib/i18n/i18n.svelte';
  import AuthCard from '$components/AuthCard.svelte';
  import Button from '$components/Button.svelte';
  import Field from '$components/Field.svelte';
  let email = $state('');
  let sent = $state(false);
  async function submit(e: SubmitEvent) {
    e.preventDefault();
    await api.POST('/api/v1/auth/password/forgot', { body: { email } });
    sent = true; // always the same message (no account enumeration)
  }
</script>

<AuthCard title={t('auth.forgot.title')}>
  {#if sent}<p role="status">{t('auth.forgot.sent')}</p>
  {:else}
    <form class="stack" onsubmit={submit}>
      <Field label={t('auth.field.email')} type="email" autocomplete="email" bind:value={email} required />
      <Button type="submit" block>{t('auth.forgot.submit')}</Button>
    </form>
  {/if}
</AuthCard>
