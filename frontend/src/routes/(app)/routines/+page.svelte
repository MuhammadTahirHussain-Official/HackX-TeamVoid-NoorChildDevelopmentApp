<script lang="ts">
  import { goto } from '$app/navigation';
  import { page } from '$app/state';
  import { api, asProblem, type Schemas } from '$lib/api/client';
  import {
    copyToWeekend,
    endForApi,
    isoWeek,
    newBlock,
    PRESETS,
    type EditBlock,
    type PresetName
  } from '$lib/daytime';
  import { problemMessage } from '$lib/errors';
  import { t } from '$lib/i18n/i18n.svelte';
  import { household, type Member } from '$lib/stores/household.svelte';
  import Button from '$components/Button.svelte';
  import Card from '$components/Card.svelte';
  import SetupProgress from '$components/SetupProgress.svelte';
  import { sectionPath, SETUP_TOTAL } from '$lib/setup';
  import Sheet from '$components/Sheet.svelte';
  import DayEditor from '$components/routines/DayEditor.svelte';

  type Routine = Schemas['RoutineOut'];
  type BlockIn = Schemas['BlockIn'];
  const KINDS = [
    'work',
    'commute',
    'cooking',
    'chores',
    'errands',
    'prayer',
    'personal_care',
    'care_for_others',
    'leisure_screen',
    'rest',
    'free',
    'already_with_child'
  ];
  const JOIN = ['chores', 'cooking', 'commute', 'errands'];
  const LIKES = ['outdoor', 'songs_stories', 'building_toys', 'helping_chores'] as const;

  let loading = $state(true);
  let routine = $state<Routine | null>(null);
  let others = $state<Member[]>([]);
  let blocks = $state<EditBlock[]>([]);
  let wake = $state('07:00');
  let sleep = $state('23:00');
  let minutes = $state(20);
  let likes = $state<string[]>([]);
  let employment = $state<Schemas['RoutineProfileIn']['employment']>('none');
  let scope = $state<'weekday' | 'weekend'>('weekday');
  let saved = $state(false);
  let error = $state<string | null>(null);
  let busy = $state(false);
  let weekOpen = $state(false);
  let weekBlocks = $state<EditBlock[]>([]);
  let weekDay = $state((new Date().getDay() + 6) % 7);
  let weekError = $state<string | null>(null);

  const hid = $derived(household.current?.id ?? '');
  const mid = $derived(page.url.searchParams.get('member'));
  /** Set while a new family is being set up: the plan follows directly after this page. */
  const toPlan = $derived(!mid && household.isGuardian && page.url.searchParams.get('next') === 'plan');
  const other = $derived(others.find((m) => m.id === mid));
  const week = isoWeek(new Date());
  const query = $derived({ household_id: hid });

  const edit = (b: Schemas['BlockOut']) =>
    newBlock({
      day_scope: b.day_scope as EditBlock['day_scope'],
      day_of_week: b.day_of_week,
      start: b.start,
      end: b.end,
      kind: b.kind,
      can_include_child: b.can_include_child,
      energy: b.energy as EditBlock['energy']
    });
  const send = (b: EditBlock): BlockIn => ({
    day_scope: b.day_scope,
    day_of_week: b.day_of_week,
    start: b.start,
    end: endForApi(b.start, b.end),
    kind: b.kind as BlockIn['kind'],
    can_include_child: b.can_include_child,
    energy: b.energy
  });

  function apply(r: Routine) {
    routine = r;
    if (r.profile) {
      wake = r.profile.wake_time;
      sleep = r.profile.sleep_time;
      minutes = r.profile.realistic_child_minutes_per_day ?? 20;
      likes = [...(r.profile.preferred_activity_types ?? [])];
      employment = r.profile.employment ?? 'none';
    }
    blocks = (r.blocks ?? []).map(edit);
    weekBlocks = (r.overrides?.[week] ?? []).map(edit);
  }
  async function load(member: string | null) {
    loading = true;
    saved = false;
    error = null;
    if (household.isGuardian) {
      const m = await api.GET('/api/v1/households/{hid}/members', { params: { path: { hid } } });
      others = (m.data ?? []).filter((x) => x.account_state === 'proxy' || x.account_state === 'offline');
    }
    const res = member
      ? await api.GET('/api/v1/households/{hid}/members/{mid}/routine', {
          params: { path: { hid, mid: member } }
        })
      : await api.GET('/api/v1/me/routine', { params: { query } });
    if (res.data) apply(res.data);
    else error = problemMessage(asProblem(res.error, res.response.status));
    loading = false;
  }
  let shownFor: string | null | undefined;
  $effect(() => {
    if (shownFor !== mid) {
      shownFor = mid;
      void load(mid);
    }
  });

  function preset(name: PresetName) {
    const p = PRESETS[name];
    wake = p.wake;
    sleep = p.sleep;
    employment = p.employment;
    blocks = p.blocks.map(([start, end, kind, join = false]) =>
      newBlock({ start, end, kind, can_include_child: join })
    );
    saved = false;
  }
  async function save() {
    busy = true;
    error = null;
    const body: Schemas['RoutineIn'] = {
      profile: {
        ...routine?.profile,
        employment,
        wake_time: wake,
        sleep_time: sleep,
        realistic_child_minutes_per_day: minutes,
        preferred_activity_types: likes as Schemas['RoutineProfileIn']['preferred_activity_types']
      },
      blocks: blocks.map(send)
    };
    const header = routine?.exists ? { 'If-Match': `"${routine.row_version}"` } : undefined;
    const res = mid
      ? await api.PUT('/api/v1/households/{hid}/members/{mid}/routine', {
          params: { path: { hid, mid }, header },
          body
        })
      : await api.PUT('/api/v1/me/routine', { params: { query, header }, body });
    if (res.data) apply(res.data);
    else error = problemMessage(asProblem(res.error, res.response.status));
    saved = !!res.data;
    busy = false;
    if (saved && toPlan) await goto('/plan?make');
  }
  async function confirm() {
    const res = await api.POST('/api/v1/me/routine/confirm', { params: { query } });
    if (res.data) apply(res.data);
    else error = problemMessage(asProblem(res.error, res.response.status));
  }
  async function saveWeek(reset = false) {
    weekError = null;
    const params = { query: { ...query, week } };
    const res = reset
      ? await api.DELETE('/api/v1/me/routine/weeks', { params })
      : await api.PUT('/api/v1/me/routine/weeks', { params, body: { blocks: weekBlocks.map(send) } });
    if (res.data) {
      apply(res.data);
      weekOpen = false;
    } else weekError = problemMessage(asProblem(res.error, res.response.status));
  }
</script>

<svelte:head><title>{t('routine.title')} · Noor</title></svelte:head>
<section class="page stack">
  {#if toPlan}<SetupProgress part="setup.child" n={SETUP_TOTAL} total={SETUP_TOTAL} />{/if}
  <h1>{other ? t('routine.title.other', { name: other.display_name }) : t('routine.title')}</h1>
  {#if loading}
    <p class="muted" aria-busy="true">{t('common.loading')}</p>
  {:else if routine}
    {#if toPlan}<p data-testid="routine-next">{t('routine.next')}</p>{/if}
    <p class="muted">{t(mid ? 'routine.estimate.note' : 'routine.private')}</p>
    {#if routine.needs_confirmation && !mid}
      <Card>
        <h2>{t('routine.confirm.title')}</h2>
        <p>{t('routine.confirm.body')}</p>
        <Button variant="primary" block onclick={confirm} data-testid="routine-confirm">
          {t('routine.confirm.yes')}
        </Button>
      </Card>
    {/if}
    <Card>
      <p><strong>{t('routine.preset')}</strong></p>
      <div class="row wrap">
        {#each Object.keys(PRESETS) as PresetName[] as p (p)}
          <button type="button" class="pill" onclick={() => preset(p)} data-testid="preset-{p}">
            {t(`routine.preset.${p}`)}
          </button>
        {/each}
      </div>
    </Card>
    <Card>
      <div class="two">
        <label>
          {t('routine.wake')}
          <input type="time" step="900" bind:value={wake} data-testid="wake" />
        </label>
        <label>
          {t('routine.sleep')}
          <input type="time" step="900" bind:value={sleep} data-testid="sleep" />
        </label>
      </div>
    </Card>
    <Card>
      <div class="row wrap tabs">
        {#each ['weekday', 'weekend'] as const as s (s)}
          <button
            type="button"
            class="pill"
            aria-pressed={scope === s}
            onclick={() => (scope = s)}
            data-testid="tab-{s}"
          >
            {t(`day.${s}`)}
          </button>
        {/each}
      </div>
      <DayEditor
        bind:blocks
        kinds={KINDS}
        {scope}
        joinable={JOIN}
        withEnergy
        onchange={() => (saved = false)}
      />
      {#if scope === 'weekday'}
        <Button
          variant="ghost"
          block
          onclick={() => (blocks = copyToWeekend(blocks))}
          data-testid="copy-weekend"
        >
          {t('editor.copy')}
        </Button>
      {/if}
    </Card>
    <Card>
      <label for="min">
        {t('routine.minutes')}: <strong>{t('common.minutes', { n: minutes })}</strong>
      </label>
      <input id="min" type="range" min="5" max="90" step="5" bind:value={minutes} />
      <fieldset>
        <legend>{t('routine.prefs')}</legend>
        {#each LIKES as l (l)}
          <label class="check">
            <input type="checkbox" value={l} bind:group={likes} />{t(`routine.pref.${l}`)}
          </label>
        {/each}
      </fieldset>
    </Card>
    {#if error}<p class="err" role="alert">{error}</p>{/if}
    {#if saved}<p role="status" class="ok" data-testid="routine-saved">{t('routine.saved')}</p>{/if}
    <Button variant="accent" block disabled={busy} onclick={save} data-testid="routine-save">
      {t(toPlan ? 'routine.saveAndPlan' : 'routine.save')}
    </Button>
    {#if toPlan}
      <div>
        <Button variant="ghost" href={sectionPath('M')} data-testid="setup-back">{t('common.back')}</Button>
      </div>
    {/if}
    {#if routine.exists && !mid}
      {#if routine.overrides?.[week]}
        <p data-testid="week-active"><strong>{t('routine.week.active')}</strong></p>
      {/if}
      <Button variant="ghost" block onclick={() => (weekOpen = true)} data-testid="week-open">
        {t('routine.week.open')}
      </Button>
    {/if}
    {#if others.length && !mid}
      <Card>
        <h2>{t('routine.others')}</h2>
        {#each others as m (m.id)}
          <p><a href="/routines?member={m.id}">{m.display_name}</a></p>
        {/each}
      </Card>
    {/if}
  {:else if error}
    <p class="err" role="alert">{error}</p>
  {/if}
</section>

<Sheet bind:open={weekOpen} title={t('routine.week.open')}>
  <div class="stack">
    <p>{t('routine.week.body')}</p>
    <div class="row wrap tabs">
      {#each [0, 1, 2, 3, 4, 5, 6] as d (d)}
        <button
          type="button"
          class="pill"
          aria-pressed={weekDay === d}
          onclick={() => (weekDay = d)}
          data-testid="week-day-{d}"
        >
          {t(`day.${d}`)}
        </button>
      {/each}
    </div>
    <DayEditor bind:blocks={weekBlocks} kinds={KINDS} scope="dow" dow={weekDay} joinable={JOIN} withEnergy />
    {#if weekError}<p class="err" role="alert">{weekError}</p>{/if}
    <Button variant="accent" block onclick={() => saveWeek()} data-testid="week-save">
      {t('routine.week.save')}
    </Button>
    {#if routine?.overrides?.[week]}
      <Button variant="ghost" block onclick={() => saveWeek(true)} data-testid="week-reset">
        {t('routine.week.reset')}
      </Button>
    {/if}
  </div>
</Sheet>

<style>
  .wrap {
    flex-wrap: wrap;
  }
  .tabs {
    margin-block-end: var(--space-3);
  }
  .pill {
    min-block-size: var(--touch);
    padding-inline: var(--space-3);
    border-radius: 999px;
    border: 1px solid var(--c-primary);
    background: #fff;
    font: inherit;
    cursor: pointer;
  }
  .pill[aria-pressed='true'] {
    background: var(--c-primary);
    color: #fff;
  }
  .two {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: var(--space-3);
  }
  .two label {
    display: grid;
    align-content: space-between;
    gap: var(--space-1);
  }
  input[type='time'],
  input[type='range'] {
    inline-size: 100%;
    min-inline-size: 0;
  }
  fieldset {
    border: 0;
    margin: var(--space-3) 0 0;
    padding: 0;
  }
  .check {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    min-block-size: var(--touch);
  }
  .ok {
    color: #1b5e20;
  }
  .err {
    color: var(--c-urgent);
  }
</style>
