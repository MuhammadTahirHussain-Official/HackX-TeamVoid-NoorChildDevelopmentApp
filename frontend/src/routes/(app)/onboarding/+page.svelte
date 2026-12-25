<script lang="ts">
  import { onMount } from 'svelte';
  import { goto } from '$app/navigation';
  import { api, asProblem, type Schemas } from '$lib/api/client';
  import { problemMessage } from '$lib/errors';
  import { t } from '$lib/i18n/i18n.svelte';
  import { household, loadHousehold, pendingInvite } from '$lib/stores/household.svelte';
  import SetupProgress from '$components/SetupProgress.svelte';
  import Card from '$components/Card.svelte';
  import Button from '$components/Button.svelte';
  import ConsentForm from '$components/household/ConsentForm.svelte';
  import SharingChoice from '$components/household/SharingChoice.svelte';
  import AddMember from '$components/household/AddMember.svelte';

  type HType = Schemas['HouseholdIn']['household_type'];
  type Step = 'type' | 'consents' | 'sharing' | 'invite' | 'done';
  const STEPS: Step[] = ['type', 'consents', 'sharing', 'invite'];
  const TYPES: HType[] = ['two_parent', 'single_parent', 'joint_family'];

  let step = $state<Step | null>(null);
  let htype = $state<HType | null>(null);
  let abroad = $state(false);
  let error = $state<string | null>(null);
  let busy = $state(false);
  const index = $derived(step ? STEPS.indexOf(step) : 0);
  /** Parents go straight on to the child; a helper has nothing more to fill in. */
  const toChild = () => goto('/child?setup');

  onMount(async () => {
    const h = household.current ?? (await loadHousehold());
    if (!h) {
      const code = pendingInvite();
      if (code) {
        await goto(`/join?code=${encodeURIComponent(code)}`, { replaceState: true });
        return;
      }
      step = 'type';
      return;
    }
    htype = h.household_type as HType;
    abroad = h.parent_abroad;
    const { data } = await api.GET('/api/v1/households/{hid}/consents', { params: { path: { hid: h.id } } });
    const pending = (data ?? []).some((c) => c.required && c.granted !== true);
    const asked = (data ?? []).some((c) => c.consent_type === 'district_insights' && c.granted !== null);
    step = pending ? 'consents' : !household.isGuardian ? 'done' : asked ? 'invite' : 'sharing';
  });

  async function saveHousehold(e: SubmitEvent) {
    e.preventDefault();
    if (!htype) {
      error = t('onboarding.type.error');
      return;
    }
    busy = true;
    error = null;
    const {
      data,
      error: err,
      response
    } = household.current
      ? await api.PATCH('/api/v1/households/{hid}', {
          params: { path: { hid: household.current.id } },
          body: { household_type: htype, parent_abroad: abroad }
        })
      : await api.POST('/api/v1/households', { body: { household_type: htype, parent_abroad: abroad } });
    busy = false;
    if (!data) {
      error = problemMessage(asProblem(err, response.status));
      return;
    }
    await loadHousehold();
    step = 'consents';
  }

  function afterConsents() {
    step = household.isGuardian ? 'sharing' : 'done';
  }
</script>

<section class="page stack" data-testid="onboarding">
  <header class="intro">
    {#if index === 0}
      <img class="scene" src="/illustrations/landing-hero-600.webp" width="600" height="400" alt="" />
      <h1>{t('onboarding.welcome')}</h1>
    {/if}
    {#if index >= 0}<SetupProgress part="setup.family" n={index + 1} total={STEPS.length} />{/if}
    <p class="muted demo" role="note">{t('onboarding.demoBanner')}</p>
  </header>

  {#if step === 'type'}
    <Card>
      <form class="stack" onsubmit={saveHousehold}>
        <h2>{t('onboarding.type.title')}</h2>
        <div class="stack" role="radiogroup" aria-label={t('onboarding.type.title')}>
          {#each TYPES as ty (ty)}
            <label class="option" class:selected={htype === ty}>
              <input type="radio" name="htype" value={ty} bind:group={htype} data-testid="type-{ty}" />
              <span>
                <strong>{t(`household.type.${ty}`)}</strong><span class="muted block">
                  {t(`household.type.${ty}.hint`)}
                </span>
              </span>
            </label>
          {/each}
        </div>
        <label class="row check">
          <input type="checkbox" bind:checked={abroad} data-testid="parent-abroad" />
          {t('household.parentAbroad')}
        </label>
        {#if error}<p class="err" role="alert">{error}</p>{/if}
        <Button type="submit" variant="accent" block disabled={busy} data-testid="type-continue">
          {t('common.continue')}
        </Button>
      </form>
    </Card>
  {:else if step === 'consents' && household.current}
    <Card>
      <h2>{t('onboarding.consents.title')}</h2>
      <p class="muted">{t('onboarding.consents.intro')}</p>
      <ConsentForm hid={household.current.id} submitLabel={t('common.continue')} onsaved={afterConsents} />
    </Card>
  {:else if step === 'sharing' && household.current}
    <Card>
      <SharingChoice hid={household.current.id} onsaved={() => (step = 'invite')} />
    </Card>
  {:else if step === 'invite' && household.current}
    <Card>
      <h2>{t('onboarding.invite.title')}</h2>
      <p class="muted">
        {household.current.household_type === 'single_parent'
          ? t('onboarding.invite.single')
          : t('onboarding.invite.intro')}
      </p>
      <AddMember hid={household.current.id} ondone={toChild} />
      <Button variant="accent" block onclick={toChild} data-testid="invite-later">
        {t('onboarding.invite.later')}
      </Button>
    </Card>
  {:else if step === 'done'}
    <Card>
      <h2>{t('onboarding.done.title')}</h2>
      <p>{t('onboarding.done.body')}</p>
      <Button href="/today" variant="accent" block>{t('nav.today')}</Button>
      <Button href="/family" variant="ghost" block>{t('onboarding.done.family')}</Button>
    </Card>
  {:else}
    <p class="muted" aria-busy="true">{t('common.loading')}</p>
  {/if}
  {#if index > 0 && household.isGuardian}
    <div>
      <Button variant="ghost" onclick={() => (step = STEPS[index - 1]!)} data-testid="setup-back">
        {t('common.back')}
      </Button>
    </div>
  {/if}
</section>

<style>
  .intro {
    text-align: center;
  }
  .scene {
    display: block;
    inline-size: calc(100% + 2 * var(--space-4));
    max-inline-size: 520px;
    block-size: auto;
    margin: calc(-1 * var(--space-4)) auto -20px;
    position: relative;
    inset-inline-start: 50%;
    translate: -50%;
    mask-image: linear-gradient(to right, #0000, #000 12%, #000 88%, #0000), linear-gradient(#000 62%, #0000);
    mask-composite: intersect;
  }
  :global([dir='rtl']) .scene {
    translate: 50%;
  }
  .demo {
    margin-block: var(--space-2) 0;
    font-size: 0.85rem;
  }
  .option {
    display: flex;
    gap: var(--space-2);
    align-items: flex-start;
    padding: var(--space-3);
    border: 1px solid var(--c-line);
    border-radius: var(--radius-md);
    min-block-size: var(--touch);
    cursor: pointer;
  }
  .option.selected {
    border-color: var(--c-primary);
    background: var(--c-primary-50);
  }
  .option input,
  .check input {
    inline-size: 22px;
    block-size: 22px;
    flex: none;
  }
  .check {
    gap: var(--space-2);
  }
  .block {
    display: block;
  }
  .err {
    color: var(--c-urgent);
    margin: 0;
  }
</style>
