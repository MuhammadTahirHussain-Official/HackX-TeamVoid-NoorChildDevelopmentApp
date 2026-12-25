<script lang="ts">
  import { onMount } from 'svelte';
  import { goto } from '$app/navigation';
  import { page } from '$app/state';
  import { api, asProblem, type Schemas } from '$lib/api/client';
  import { endForApi, newBlock, type EditBlock } from '$lib/daytime';
  import { problemMessage } from '$lib/errors';
  import { i18n, t } from '$lib/i18n/i18n.svelte';
  import { missingLabel, type Questionnaire } from '$lib/intake';
  import { sectionPath, SETUP, SETUP_TOTAL } from '$lib/setup';
  import { household } from '$lib/stores/household.svelte';
  import Button from '$components/Button.svelte';
  import Card from '$components/Card.svelte';
  import ProgressBar from '$components/ProgressBar.svelte';
  import QuestionField from '$components/child/QuestionField.svelte';
  import RangeList, { type RangeItem } from '$components/child/RangeList.svelte';
  import SetupProgress from '$components/SetupProgress.svelte';
  import SampleBadge from '$components/SampleBadge.svelte';
  import DayEditor from '$components/routines/DayEditor.svelte';

  type Reason = Schemas['TimePrefIn']['reason'];
  type TriggerIn = Schemas['ScreenTriggerIn'];
  const KINDS = [
    'meal',
    'nap',
    'bath',
    'dressing',
    'toileting',
    'screen',
    'independent_play',
    'play_with_adult',
    'outdoor',
    'daycare_school',
    'madrassa',
    'therapy',
    'travel',
    'errands',
    'visiting',
    'other'
  ];
  const REASONS = ['alert_happy', 'hungry', 'tired', 'after_school', 'other'];
  const CONTEXTS = [
    'meal',
    'cooking',
    'parent_rest',
    'travel',
    'bedtime',
    'visitors',
    'calming',
    'background_tv',
    'other'
  ];

  let n = $state<Questionnaire | null>(null);
  let cid = $state('');
  let submitted = $state(false);
  let finishing = $state(false);
  let answers = $state<Record<string, unknown>>({});
  let blocks = $state<EditBlock[]>([]);
  let version = $state(0);
  let best = $state<RangeItem[]>([]);
  let worst = $state<RangeItem[]>([]);
  let triggers = $state<RangeItem[]>([]);
  let rawPrefs: Schemas['TimePrefOut'][] = [];
  /** Screen-time rows by list id, so fields this screen does not edit survive a save. */
  let rawTriggers: Record<number, Schemas['ScreenTriggerOut']> = {};
  let scope = $state<'weekday' | 'weekend'>('weekday');
  let status = $state<string | null>(null);
  let error = $state<string | null>(null);
  let loadedFor = $state('');

  const id = $derived(page.url.searchParams.get('section') ?? 'A');
  const index = $derived(n ? n.sections.findIndex((s) => s.id === id) : -1);
  const section = $derived(n?.sections[index]);
  const guardian = $derived(household.isGuardian);
  /** First-time setup: only the few questions a first plan needs, one short page after another. */
  const setup = $derived(guardian && page.url.searchParams.has('setup') && id in SETUP);
  const order = Object.keys(SETUP);
  let saving: Promise<unknown> = Promise.resolve();
  /** Helpers only suggest; private and free-text questions are never open to suggestions. */
  const questions = $derived(
    (section?.questions ?? []).filter((q) =>
      setup ? SETUP[id]!.includes(q.code) : guardian || (!q.private && q.type !== 'text')
    )
  );
  const params = $derived({ path: { cid } });

  function outcome(res: { response: Response; error?: unknown }, message = 'intake.saved'): boolean {
    error = res.response.ok ? null : problemMessage(asProblem(res.error, res.response.status));
    status = res.response.ok ? t(message) : null;
    return res.response.ok;
  }

  onMount(async () => {
    const hid = household.current?.id ?? '';
    const [q, kids] = await Promise.all([
      api.GET('/api/v1/intake-questionnaires/current'),
      api.GET('/api/v1/households/{hid}/children', { params: { path: { hid } } })
    ]);
    const child = kids.data?.[0];
    if (!child) {
      await goto('/child', { replaceState: true });
      return;
    }
    cid = child.id;
    submitted = child.intake_submitted;
    n = q.data as unknown as Questionnaire;
  });

  $effect(() => {
    if (n && cid && id !== loadedFor) void loadSection(id);
  });

  async function loadSection(s: string) {
    status = null;
    error = null;
    const res = await api.GET('/api/v1/children/{cid}/answers/{section}', {
      params: { path: { cid, section: s } }
    });
    answers = { ...(res.data?.answers ?? {}) };
    if (s === 'B' && guardian) {
      const [tl, prefs] = await Promise.all([
        api.GET('/api/v1/children/{cid}/timeline', { params }),
        api.GET('/api/v1/children/{cid}/time-preferences', { params })
      ]);
      setTimeline(tl.data);
      setPrefs(prefs.data ?? []);
    }
    if (s === 'C' && guardian) {
      const rows = (await api.GET('/api/v1/children/{cid}/screen-triggers', { params })).data ?? [];
      rawTriggers = Object.fromEntries(rows.map((r, i) => [i + 1, r]));
      triggers = rows.map((r, i) => ({
        id: i + 1,
        start: r.start,
        end: r.end,
        tag: r.context,
        dow_mask: r.dow_mask
      }));
    }
    loadedFor = s;
  }
  function setTimeline(d?: Schemas['TimelineOut']) {
    if (!d) return;
    version = d.row_version;
    blocks = d.blocks.map((b) =>
      newBlock({
        start: b.start,
        end: b.end,
        kind: b.block_type,
        day_scope: b.day_scope as EditBlock['day_scope'],
        day_of_week: b.day_of_week,
        meal_anchor: b.meal_anchor,
        who: b.who_usually_present
      })
    );
  }
  function setPrefs(rows: Schemas['TimePrefOut'][]) {
    rawPrefs = rows;
    const of = (kind: string) =>
      rows
        .filter((r) => r.kind === kind && (!r.derived || r.confirmed))
        .map((r, i) => ({ id: i + 1, start: r.start, end: r.end, tag: r.reason, dow_mask: r.dow_mask }));
    best = of('best');
    worst = of('worst');
  }

  async function answer(code: string, value: unknown) {
    const before = answers[code];
    answers[code] = value;
    const ok = guardian
      ? outcome(
          await api.PUT('/api/v1/children/{cid}/answers/{section}', {
            params: { path: { cid, section: id } },
            body: { answers: { [code]: value } }
          })
        )
      : outcome(
          await api.POST('/api/v1/children/{cid}/edit-suggestions', {
            params,
            body: { question_code: code, proposed_answer: value }
          }),
          'intake.suggest.sent'
        );
    if (!ok) answers[code] = before;
  }
  async function saveTimeline() {
    const res = await api.PUT('/api/v1/children/{cid}/timeline', {
      params: { ...params, header: { 'If-Match': `"${version}"` } },
      body: {
        weekend_same_as_weekday: false,
        blocks: blocks.map((b) => ({
          day_scope: b.day_scope,
          day_of_week: b.day_of_week,
          start: b.start,
          end: endForApi(b.start, b.end),
          block_type: b.kind as Schemas['TimelineBlockIn']['block_type'],
          meal_anchor: b.meal_anchor as Schemas['TimelineBlockIn']['meal_anchor'],
          who_usually_present: b.who
        }))
      }
    });
    if (outcome(res)) setTimeline(res.data);
  }
  async function savePrefs(nextBest: RangeItem[], nextWorst: RangeItem[]) {
    best = nextBest;
    worst = nextWorst;
    const item = (kind: 'best' | 'worst') => (r: RangeItem) => ({
      kind,
      dow_mask: r.dow_mask,
      start: r.start,
      end: r.end,
      reason: r.tag as Reason,
      derived: false,
      confirmed: true
    });
    const open = rawPrefs
      .filter((p) => p.derived && !p.confirmed)
      .map((p) => ({
        kind: 'worst' as const,
        dow_mask: p.dow_mask,
        start: p.start,
        end: p.end,
        reason: p.reason as Reason,
        derived: true,
        confirmed: false
      }));
    outcome(
      await api.PUT('/api/v1/children/{cid}/time-preferences', {
        params,
        body: { items: [...best.map(item('best')), ...worst.map(item('worst')), ...open] }
      })
    );
  }
  async function saveTriggers(items: RangeItem[]) {
    triggers = items;
    outcome(
      await api.PUT('/api/v1/children/{cid}/screen-triggers', {
        params,
        body: {
          items: items.map((r) => {
            const old = rawTriggers[r.id];
            return {
              dow_mask: r.dow_mask,
              start: r.start,
              end: r.end,
              context: r.tag as TriggerIn['context'],
              device: (old?.device ?? 'mixed') as TriggerIn['device'],
              child_self: old?.child_self ?? false,
              who_gives_member_id: old?.who_gives_member_id ?? null
            };
          })
        }
      })
    );
  }
  /** Straight on: child's questions, then the parent's own day, then the plan. */
  async function finish() {
    if (!guardian) return goto('/child');
    finishing = true;
    const [open, profile] = await Promise.all([
      api.GET('/api/v1/children/{cid}/intake', { params }),
      api.GET('/api/v1/children/{cid}/profile', { params })
    ]);
    const ready = profile.data?.routine_ready;
    const left = open.data?.missing[0];
    if (left && setup) return goto(sectionPath(left.section));
    if (!open.data || left || (submitted && ready && !setup)) return goto('/child');
    if (!submitted) {
      const res = await api.POST('/api/v1/children/{cid}/intake/submit', { params });
      if (!outcome(res)) {
        finishing = false;
        return;
      }
    }
    await goto(ready && !setup ? '/plan?make' : '/routines?next=plan');
  }
  /** Setup: save what is on the page, then go on only when nothing needed is left open here. */
  async function next() {
    finishing = true;
    await saving;
    if (id === 'B' && blocks.length) await saveTimeline();
    if (!error) {
      const { data } = await api.GET('/api/v1/children/{cid}/intake', { params });
      const open = data?.missing.find((m) => m.section === id);
      const at = order.indexOf(id);
      if (open) error = t('setup.missing', { what: missingLabel(n!, open.field, i18n.locale) });
      else if (at < order.length - 1) await goto(sectionPath(order[at + 1]!));
      else await finish();
    }
    finishing = false;
  }
  function back() {
    const at = order.indexOf(id);
    return goto(at ? sectionPath(order[at - 1]!) : '/child?setup');
  }
  const go = (delta: number) => goto(`/child/intake?section=${n!.sections[index + delta]!.id}`);
</script>

<svelte:head><title>{section?.[i18n.locale] ?? t('child.title')} · Noor</title></svelte:head>
<section class="page stack">
  {#if !setup}<a href="/child">{t('intake.back')}</a>{/if}
  {#if !section || loadedFor !== id}
    <p class="muted" aria-busy="true">{t('common.loading')}</p>
  {:else}
    {#if setup}
      <SetupProgress part="setup.child" n={order.indexOf(id) + 2} total={SETUP_TOTAL} />
    {:else}
      <p class="muted">{t('intake.step', { n: index + 1, total: n!.sections.length })}</p>
      <ProgressBar value={index + 1} max={n!.sections.length} label={section[i18n.locale]} />
    {/if}
    <h1 data-testid="intake-section">{section[i18n.locale]}</h1>
    <SampleBadge />
    {#if !guardian}<p>{t('intake.suggest.note')}</p>{/if}
    {#each questions as q (q.code)}
      <Card>
        <QuestionField {q} n={n!} value={answers[q.code]} onanswer={(v) => (saving = answer(q.code, v))} />
      </Card>
    {/each}
    {#if id === 'B' && guardian}
      <Card>
        <h2>{t('intake.timeline.title')}</h2>
        <p class="muted">{t('intake.timeline.hint')}</p>
        <div class="row tabs">
          {#each ['weekday', 'weekend'] as const as s (s)}
            <button type="button" aria-pressed={scope === s} onclick={() => (scope = s)}>
              {t(`day.${s}`)}
            </button>
          {/each}
        </div>
        <DayEditor bind:blocks kinds={KINDS} {scope} withMeals />
        {#if !setup}
          <Button variant="primary" block onclick={saveTimeline} data-testid="timeline-save">
            {t('common.save')}
          </Button>
        {/if}
      </Card>
    {/if}
    {#if id === 'B' && guardian && !setup}
      <Card>
        <h2>{t('intake.best.title')}</h2>
        <p class="muted">{t('intake.best.hint')}</p>
        <RangeList
          items={best}
          tags={REASONS}
          prefix="reason"
          testid="best"
          max={3}
          onsave={(x) => savePrefs(x, worst)}
        />
      </Card>
      <Card>
        <h2>{t('intake.worst.title')}</h2>
        <RangeList
          items={worst}
          tags={REASONS.slice(1)}
          prefix="reason"
          testid="worst"
          max={6}
          onsave={(x) => savePrefs(best, x)}
        />
      </Card>
    {/if}
    {#if id === 'C' && guardian}
      <Card>
        <h2>{t('intake.triggers.title')}</h2>
        <p class="muted">{t('intake.triggers.hint')}</p>
        <RangeList
          items={triggers}
          tags={CONTEXTS}
          prefix="context"
          testid="triggers"
          onsave={(x) => (saving = saveTriggers(x))}
        />
      </Card>
    {/if}
    <p class="status" role="status" data-testid="intake-status">{status ?? ''}</p>
    {#if error}<p class="err" role="alert">{error}</p>{/if}
    <div class="row nav">
      {#if setup}
        <Button variant="ghost" onclick={back} data-testid="setup-back">{t('common.back')}</Button>
        <Button variant="primary" disabled={finishing} onclick={next} data-testid="setup-next">
          {t('common.next')}
        </Button>
      {:else if index > 0}<Button variant="ghost" onclick={() => go(-1)}>{t('common.back')}</Button>{/if}
      {#if setup}<!-- shown above -->{:else if index < n!.sections.length - 1}
        <Button variant="primary" onclick={() => go(1)} data-testid="intake-next">{t('common.next')}</Button>
      {:else}
        <Button variant="accent" disabled={finishing} onclick={finish} data-testid="intake-done">
          {t('common.done')}
        </Button>
      {/if}
    </div>
  {/if}
</section>

<style>
  .tabs button {
    min-block-size: var(--touch);
    padding-inline: var(--space-3);
    border-radius: 999px;
    border: 1px solid var(--c-primary);
    background: #fff;
    font: inherit;
    cursor: pointer;
  }
  .tabs button[aria-pressed='true'] {
    background: var(--c-primary);
    color: #fff;
  }
  .tabs {
    flex-wrap: wrap;
    margin-block-end: var(--space-3);
  }
  .nav {
    justify-content: space-between;
  }
  .status {
    color: #1b5e20;
    min-block-size: 1.5em;
    margin: 0;
  }
  .err {
    color: var(--c-urgent);
  }
</style>
