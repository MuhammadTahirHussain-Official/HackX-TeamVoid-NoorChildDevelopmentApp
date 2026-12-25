<script lang="ts">
  import { onMount } from 'svelte';
  import { goto } from '$app/navigation';
  import { page } from '$app/state';
  import { api, asProblem, type Schemas } from '$lib/api/client';
  import { problemMessage } from '$lib/errors';
  import { i18n, t } from '$lib/i18n/i18n.svelte';
  import { ageParts, labels, missingLabel, type Questionnaire } from '$lib/intake';
  import { sectionPath, SETUP_TOTAL } from '$lib/setup';
  import { household } from '$lib/stores/household.svelte';
  import Avatar from '$components/Avatar.svelte';
  import Button from '$components/Button.svelte';
  import Card from '$components/Card.svelte';
  import ProgressBar from '$components/ProgressBar.svelte';
  import SetupProgress from '$components/SetupProgress.svelte';
  import SampleBadge from '$components/SampleBadge.svelte';
  import ChildNotes from '$components/care/ChildNotes.svelte';
  import CreateChild from '$components/child/CreateChild.svelte';

  let loading = $state(true);
  let error = $state<string | null>(null);
  let child = $state<Schemas['ChildOut'] | null>(null);
  let profile = $state<Schemas['ProfileOut'] | null>(null);
  let intake = $state<Schemas['IntakeStatusOut'] | null>(null);
  let n = $state<Questionnaire | null>(null);
  let prefs = $state<Schemas['TimePrefOut'][]>([]);
  let suggestions = $state<Schemas['SuggestionOut'][]>([]);
  let busy = $state(false);

  const hid = $derived(household.current?.id ?? '');
  const guardian = $derived(household.isGuardian);
  /** Step 1 of the setup: add the child, or come back to change these first answers. */
  const setup = $derived(guardian && (!child || page.url.searchParams.has('setup')));
  const unconfirmed = $derived(prefs.filter((p) => p.derived && !p.confirmed));
  const pending = $derived(suggestions.filter((s) => s.status === 'pending'));
  const snap = $derived(profile?.snapshot as Record<string, unknown> | null | undefined);
  const questions = $derived(n?.sections.flatMap((s) => s.questions) ?? []);

  async function load() {
    const kids = await api.GET('/api/v1/households/{hid}/children', { params: { path: { hid } } });
    if (!kids.data) {
      error = problemMessage(asProblem(kids.error, kids.response.status));
      loading = false;
      return;
    }
    child = kids.data[0] ?? null;
    if (child) {
      const params = { path: { cid: child.id } };
      const [q, p, i, tp, s] = await Promise.all([
        api.GET('/api/v1/intake-questionnaires/current'),
        api.GET('/api/v1/children/{cid}/profile', { params }),
        api.GET('/api/v1/children/{cid}/intake', { params }),
        api.GET('/api/v1/children/{cid}/time-preferences', { params }),
        api.GET('/api/v1/children/{cid}/edit-suggestions', { params })
      ]);
      n = (q.data as unknown as Questionnaire) ?? null;
      profile = p.data ?? null;
      intake = i.data ?? null;
      prefs = tp.data ?? [];
      suggestions = s.data ?? [];
    }
    loading = false;
  }
  onMount(load);

  async function run(call: Promise<{ error?: unknown; response: Response }>) {
    busy = true;
    const res = await call;
    error = res.response.ok ? null : problemMessage(asProblem(res.error, res.response.status));
    await load();
    busy = false;
  }
  async function submit() {
    await run(api.POST('/api/v1/children/{cid}/intake/submit', { params: { path: { cid: child!.id } } }));
    if (!error) await goto(profile?.routine_ready ? '/plan?make' : '/routines?next=plan');
  }
  const decide = (sid: string, decision: 'approve' | 'reject') =>
    run(
      api.POST('/api/v1/edit-suggestions/{sid}/decision', {
        params: { path: { sid } },
        body: { decision }
      })
    );
  const answerDerived = (keep: boolean) =>
    run(
      api.PUT('/api/v1/children/{cid}/time-preferences', {
        params: { path: { cid: child!.id } },
        body: {
          items: prefs
            .filter((p) => keep || !p.derived || p.confirmed)
            .map((p) => ({
              kind: p.kind as 'best' | 'worst',
              dow_mask: p.dow_mask,
              start: p.start,
              end: p.end,
              reason: p.reason as Schemas['TimePrefIn']['reason'],
              derived: p.derived,
              confirmed: true
            }))
        }
      })
    );
  const list = (code: string, v: unknown) =>
    n ? labels(n, code, v, i18n.locale).join(i18n.locale === 'ur' ? '، ' : ', ') : '';
</script>

<svelte:head><title>{t('child.title')} · Noor</title></svelte:head>
<section class="page stack">
  {#if loading}
    <p class="muted" aria-busy="true">{t('common.loading')}</p>
  {:else if !child || setup}
    {#if error}
      <Card>
        <p role="alert">{error}</p>
        <Button href="/privacy" variant="primary">{t('common.continue')}</Button>
      </Card>
    {:else if guardian}
      <SetupProgress part="setup.child" n={1} total={SETUP_TOTAL} />
      <Card><CreateChild {hid} {child} oncreated={() => goto(sectionPath('A'))} /></Card>
      <div>
        <Button variant="ghost" href="/onboarding" data-testid="setup-back">{t('common.back')}</Button>
      </div>
    {:else}
      <Card><p>{t('child.create.waiting')}</p></Card>
    {/if}
  {:else}
    <header class="row head">
      <Avatar name={child.nickname} avatar={child.avatar_code} size={72} />
      <div>
        <h1 data-testid="child-name">{child.nickname}</h1>
        <p class="muted" data-testid="child-age">{t('child.age', ageParts(child.age_months))}</p>
      </div>
    </header>
    <SampleBadge />
    {#if error}<p class="err" role="alert">{error}</p>{/if}
    {#if child.status === 'aged_out'}<Card><p>{t('child.aged_out')}</p></Card>{/if}

    {#if guardian && pending.length}
      <Card>
        <h2>{t('child.suggestions.title')}</h2>
        {#each pending as s (s.id)}
          <div class="stack" data-testid="suggestion">
            <p>
              <strong>{questions.find((q) => q.code === s.question_code)?.[i18n.locale]}</strong><br />
              {list(s.question_code, s.proposed_answer) || String(s.proposed_answer)}
            </p>
            <div class="row wrap">
              <Button
                variant="primary"
                disabled={busy}
                onclick={() => decide(s.id, 'approve')}
                data-testid="suggestion-approve"
              >
                {t('child.suggestions.approve')}
              </Button>
              <Button variant="ghost" disabled={busy} onclick={() => decide(s.id, 'reject')}>
                {t('child.suggestions.reject')}
              </Button>
            </div>
          </div>
        {/each}
      </Card>
    {/if}

    {#if guardian && intake && child.status === 'active'}
      <Card>
        {#if intake.missing.length}
          <h2>{t('child.missing.title')}</h2>
          <ul data-testid="missing">
            {#each intake.missing as m (m.field)}
              <li>
                <a href="/child/intake?section={m.section}">
                  {n ? missingLabel(n, m.field, i18n.locale) : m.field}
                </a>
              </li>
            {/each}
          </ul>
          <Button href={sectionPath(intake.missing[0]!.section)} variant="accent" block>
            {t('common.continue')}
          </Button>
        {:else if !child.intake_submitted}
          <p>{t('child.ready.done')}</p>
          <Button variant="accent" block disabled={busy} onclick={submit} data-testid="intake-submit">
            {t('child.ready.submit')}
          </Button>
        {:else}
          <p data-testid="intake-complete">{t('child.ready.done')}</p>
          {#if !profile?.routine_ready}
            <Button href="/routines?next=plan" variant="accent" block>{t('child.ready.routine')}</Button>
          {/if}
        {/if}
      </Card>
    {/if}

    {#if guardian && unconfirmed.length}
      <Card>
        <h2>{t('child.worst.confirm.title')}</h2>
        <p>{t('child.worst.confirm.body')}</p>
        <ul data-testid="derived-worst">
          {#each unconfirmed as d (d.id)}
            <li><bdi dir="ltr">{d.start}–{d.end}</bdi> · {t(`reason.${d.reason}`)}</li>
          {/each}
        </ul>
        <div class="row wrap">
          <Button
            variant="primary"
            disabled={busy}
            onclick={() => answerDerived(true)}
            data-testid="derived-confirm"
          >
            {t('child.worst.confirm.yes')}
          </Button>
          <Button variant="ghost" disabled={busy} onclick={() => answerDerived(false)}>
            {t('child.worst.confirm.no')}
          </Button>
        </div>
      </Card>
    {/if}

    {#if guardian}<ChildNotes cid={child.id} {n} />{/if}

    {#if snap}
      {@const calming = list('I.calming_strategies', snap.calming_strategies)}
      <Card>
        <h2>{t('child.summary')}</h2>
        <dl data-testid="child-summary">
          <dt>{t('child.summary.interests')}</dt>
          <dd>{list('L.interests', snap.interest_tags)}</dd>
          <dt>{t('child.summary.communication')}</dt>
          <dd>{list('D.communication_level', snap.communication_level)}</dd>
          <dt>{t('child.summary.day')}</dt>
          <dd>
            {t('child.summary.dayTimes', { wake: String(snap.wake_time), bed: String(snap.bed_time) })}
          </dd>
          {#if calming}
            <dt>{t('child.summary.calming')}</dt>
            <dd>{calming}</dd>
          {/if}
          <dt>{t('child.summary.materials')}</dt>
          <dd>{list('M.materials', snap.materials)}</dd>
        </dl>
      </Card>
    {/if}

    {#if n && intake}
      <h2>{t('child.sections')}</h2>
      <p class="muted">{t('child.sections.why')}</p>
      {#each n.sections as s (s.id)}
        {@const p = intake.sections.find((x) => x.section === s.id)}
        <a class="section" href="/child/intake?section={s.id}" data-testid="section-{s.id}">
          <strong>{s[i18n.locale]}</strong>
          {#if s.questions.some((q) => q.essential)}<span class="small">{t('child.essential')}</span>{/if}
          {#if p && guardian}
            <span class="muted small">
              {t('child.sections.progress', { done: p.answered_by_me, total: p.total })}
            </span>
            <ProgressBar value={p.answered_by_me} max={p.total} label={s[i18n.locale]} />
          {/if}
        </a>
      {/each}
    {/if}
  {/if}
</section>

<style>
  .head {
    gap: var(--space-3);
  }
  .head h1,
  .head p {
    margin: 0;
  }
  .section {
    display: grid;
    gap: var(--space-1);
    padding: var(--space-3);
    border-radius: var(--radius-md);
    background: #fff;
    color: inherit;
    text-decoration: none;
    border: 1px solid var(--c-primary-50);
  }
  .section:hover,
  .section:focus-visible {
    border-color: var(--c-primary);
  }
  .small {
    font-size: 0.85rem;
  }
  dt {
    font-weight: 600;
  }
  dd {
    margin: 0 0 var(--space-2);
  }
  .wrap {
    flex-wrap: wrap;
  }
  .err {
    color: var(--c-urgent);
  }
</style>
