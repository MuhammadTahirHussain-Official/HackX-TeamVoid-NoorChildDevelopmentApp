<script lang="ts">
  import { api, asProblem, type Schemas } from '$lib/api/client';
  import { problemMessage } from '$lib/errors';
  import { t } from '$lib/i18n/i18n.svelte';
  import { household } from '$lib/stores/household.svelte';
  import { toasts } from '$lib/stores/toast.svelte';
  import Button from '$components/Button.svelte';

  type HType = Schemas['HouseholdIn']['household_type'];
  const TYPES: HType[] = ['two_parent', 'single_parent', 'joint_family'];
  let htype = $state<HType>((household.current?.household_type as HType | undefined) ?? 'two_parent');
  let abroad = $state(household.current?.parent_abroad ?? false);
  let error = $state<string | null>(null);

  async function save(e: SubmitEvent) {
    e.preventDefault();
    if (!household.current) return;
    error = null;
    const {
      data,
      error: err,
      response
    } = await api.PATCH('/api/v1/households/{hid}', {
      params: { path: { hid: household.current.id } },
      body: { household_type: htype, parent_abroad: abroad }
    });
    if (data) {
      household.current = data;
      toasts.show(t('toast.saved'));
    } else error = problemMessage(asProblem(err, response.status));
  }
</script>

<form class="stack" onsubmit={save} data-testid="household-settings">
  <h2>{t('settings.household.title')}</h2>
  <label for="htype">{t('onboarding.type.title')}</label>
  <select id="htype" bind:value={htype}>
    {#each TYPES as ty (ty)}<option value={ty}>{t(`household.type.${ty}`)}</option>{/each}
  </select>
  <label class="row check">
    <input type="checkbox" bind:checked={abroad} />
    {t('household.parentAbroad')}
  </label>
  <p class="muted small">{t('settings.household.replan')}</p>
  {#if error}<p class="err" role="alert">{error}</p>{/if}
  <Button type="submit" variant="primary">{t('common.save')}</Button>
</form>

<style>
  select {
    inline-size: 100%;
  }
  .check {
    gap: var(--space-2);
  }
  .small {
    font-size: 0.85rem;
    margin: 0;
  }
  .err {
    color: var(--c-urgent);
    margin: 0;
  }
</style>
