<script lang="ts">
  /** Staff console (UI_SPEC screen 11): counts, switches, settings, reviews, evaluation and staff log. No family data. */
  import { onMount } from 'svelte';
  import { goto } from '$app/navigation';
  import { rest } from '$lib/care.svelte';
  import { shortDateTime } from '$lib/dates';
  import type { SessionOut } from '$lib/api/client';
  import { i18n, t } from '$lib/i18n/i18n.svelte';
  import { logout, restoreSession, session, signedIn } from '$lib/stores/session.svelte';
  import Badge from '$components/Badge.svelte';
  import Button from '$components/Button.svelte';
  import Card from '$components/Card.svelte';

  type Num = number | string;
  interface Overview {
    households: Num;
    children: Num;
    active_plans: Num;
    sessions_7d: Num;
    assistant_7d: Record<string, Num>;
    ratings_7d: Record<string, Num>;
    safety_7d: Record<string, Num>;
    referrals_open: Record<string, Num>;
    ai_usage_24h: { provider: string; calls: number; errors: number; tokens: number; avg_ms: number }[];
    ai_calls: number;
    ai_cap: number;
    ai_alert: boolean;
    directory: { listed: number; verified: number };
    videos_to_check: number;
    content_version: string;
  }
  interface Content {
    files: { file: string; version: Num | null; review_status: string; sha256: string }[];
    items: { slug: string; kind: string; title: string; off: string | null }[];
  }
  interface Config {
    values: { key: string; value: boolean | number; default: boolean | number; low: number; high: number }[];
    history: { key: string; value: unknown; reason: string; by: string; at: string }[];
  }
  interface Log {
    at: string;
    by: string;
    action: string;
    changes: Record<string, unknown>;
  }
  interface Evaluation {
    date: string | null;
    metrics: { name: string; value: string; threshold: string; status: string }[];
    samples: { question: string; answer: string; outcome: string }[];
  }

  const TABS = ['overview', 'content', 'config', 'eval', 'audit'] as const;
  let tab = $state<(typeof TABS)[number]>('overview');
  let phase = $state<'loading' | 'code' | 'open' | 'denied'>('loading');
  let role = $state('');
  let code = $state('');
  let setupKey = $state('');
  let error = $state<string | null>(null);
  let over = $state<Overview | null>(null);
  let content = $state<Content | null>(null);
  let config = $state<Config | null>(null);
  let log = $state<Log[]>([]);
  let evaluation = $state<Evaluation | null>(null);
  let filter = $state('');
  let reason = $state('');
  let record = $state<{ path: string; text: string } | null>(null);
  let reviewer = $state('');
  let qualification = $state('');
  const items = $derived(
    (content?.items ?? []).filter((i) => `${i.slug} ${i.title}`.toLowerCase().includes(filter.toLowerCase()))
  );

  onMount(async () => {
    if (!(await restoreSession())) {
      await goto('/login?next=/admin', { replaceState: true });
      return;
    }
    await enter();
  });
  async function enter() {
    const who = await rest<{ role: string }>('GET', '/admin/whoami');
    role = who.data?.role ?? '';
    phase = who.data ? 'open' : who.status === 403 ? 'code' : 'denied';
    if (phase === 'open') await load();
  }
  async function setup() {
    const r = await rest<{ secret: string }>('POST', '/auth/mfa/setup');
    setupKey = r.data?.secret ?? '';
    error = r.error;
  }
  async function verify(e: SubmitEvent) {
    e.preventDefault();
    const r = await rest<SessionOut>('POST', '/auth/mfa/verify', { code: code.trim() });
    error = r.error;
    if (r.data) {
      await signedIn(r.data);
      await enter();
    }
  }
  async function load() {
    error = null;
    if (tab === 'overview') over = (await rest<Overview>('GET', '/admin/overview')).data;
    if (tab === 'content') content = (await rest<Content>('GET', '/admin/content')).data;
    if (tab === 'config') config = (await rest<Config>('GET', '/admin/config')).data;
    if (tab === 'eval') evaluation = (await rest<Evaluation>('GET', '/admin/eval')).data;
    if (tab === 'audit') {
      const r = await rest<Log[]>('GET', '/admin/audit');
      log = r.data ?? [];
      error = r.error;
    }
  }
  async function act(method: 'POST' | 'PUT', path: string, body: object = {}) {
    const r = await rest(method, `/admin/${path}`, { reason, ...body });
    if (r.error) error = r.error;
    else {
      reason = '';
      await load();
    }
  }
  async function sign(file: string, decision: string) {
    const r = await rest<{ path: string; text: string }>('POST', '/admin/content/review-record', {
      file,
      decision,
      reviewer,
      qualification
    });
    error = r.error;
    record = r.data;
  }
</script>

<svelte:head><title>Noor · {t('admin.title')}</title></svelte:head>

<main class="wide stack" data-testid="admin">
  <header class="row">
    <h1>{t('admin.title')}</h1>
    <Badge tone="warn">{t('admin.fictional')}</Badge>
    <span class="muted">{session.user?.display_name} {role}</span>
    {#if session.user}
      <Button
        variant="ghost"
        onclick={() => logout().then(() => goto('/login?next=/admin'))}
        data-testid="staff-logout"
      >
        {t('auth.logout')}
      </Button>
    {/if}
  </header>
  {#if error}<p role="alert">{error}</p>{/if}

  {#if phase === 'loading'}
    <p aria-busy="true">{t('common.loading')}</p>
  {:else if phase === 'denied'}
    <Card>
      <p>{t('admin.denied')}</p>
      <a href="/today">{t('nav.today')}</a>
    </Card>
  {:else if phase === 'code'}
    <Card>
      <form class="stack" onsubmit={verify}>
        <label for="totp">{t('admin.code')}</label>
        <input
          id="totp"
          inputmode="numeric"
          autocomplete="one-time-code"
          maxlength="6"
          bind:value={code}
          data-testid="totp"
        />
        <Button type="submit" data-testid="totp-go">{t('admin.verify')}</Button>
        <Button variant="ghost" onclick={setup}>{t('admin.setup')}</Button>
        {#if setupKey}<p>{t('admin.setupKey')} <code>{setupKey}</code></p>{/if}
      </form>
    </Card>
  {:else}
    <div class="row" role="tablist" aria-label={t('admin.title')}>
      {#each TABS as x (x)}
        <button
          type="button"
          role="tab"
          aria-selected={tab === x}
          onclick={() => {
            tab = x;
            void load();
          }}
        >
          {t(`admin.tab.${x}`)}
        </button>
      {/each}
    </div>

    {#if tab === 'overview' && over}
      <div class="grid">
        {#each [['households', over.households], ['children', over.children], ['plans', over.active_plans], ['sessions', over.sessions_7d]] as [k, v] (k)}
          <Card>
            <p class="muted">{t(`admin.count.${k}`)}</p>
            <strong class="big">{v}</strong>
          </Card>
        {/each}
        {#each [['assistant', over.assistant_7d], ['ratings', over.ratings_7d], ['safety', over.safety_7d], ['referrals', over.referrals_open]] as [k, g] (k)}
          <Card>
            <p class="muted">{t(`admin.count.${k}`)}</p>
            {#each Object.entries(g as Record<string, Num>) as [name, n] (name)}
              <p class="line"><span>{name}</span><strong>{n}</strong></p>
            {:else}<p>0</p>{/each}
          </Card>
        {/each}
        <Card>
          <p class="muted">{t('admin.count.ai')}</p>
          <p>
            {over.ai_calls} / {over.ai_cap}
            {#if over.ai_alert}<Badge tone="warn">80%</Badge>{/if}
          </p>
          {#each over.ai_usage_24h as u (u.provider)}
            <p class="line"><span>{u.provider}</span><span>{u.calls} · {u.errors} ✕ · {u.avg_ms} ms</span></p>
          {/each}
        </Card>
        <Card>
          <p class="muted">{t('admin.count.links')}</p>
          <p class="line">
            <span>{t('support.title')}</span><strong>
              {over.directory.verified}/{over.directory.listed}
            </strong>
          </p>
          <p class="line"><span>YouTube</span><strong>{over.videos_to_check}</strong></p>
          <p class="line"><span>{t('admin.version')}</span><code>{over.content_version}</code></p>
        </Card>
      </div>
    {/if}

    {#if tab === 'content' || tab === 'config'}
      <label class="stack">
        {t('admin.reason')} <input bind:value={reason} maxlength="200" data-testid="reason" />
      </label>
    {/if}

    {#if tab === 'content' && content}
      <p class="muted">{t('admin.reviewHow')}</p>
      <div class="row">
        <label>{t('admin.reviewer')} <input bind:value={reviewer} /></label>
        <label>{t('admin.qualification')} <input bind:value={qualification} /></label>
      </div>
      {#if record}
        <Card>
          <p><code>{record.path}</code></p>
          <pre data-testid="record">{record.text}</pre>
        </Card>
      {/if}
      {#each content.files as f (f.file)}
        <p class="line">
          <span>
            <code>{f.file}</code>
            <Badge tone={f.review_status === 'approved' ? 'success' : 'warn'}>{f.review_status}</Badge>
          </span>
          <span class="row">
            <button type="button" onclick={() => sign(f.file, 'approved')}>{t('admin.approve')}</button>
            <button type="button" onclick={() => sign(f.file, 'changes_needed')}>{t('admin.changes')}</button>
          </span>
        </p>
      {/each}
      <label>{t('admin.find')} <input type="search" bind:value={filter} data-testid="find" /></label>
      {#each items as i (i.slug)}
        <p class="line" data-testid="item">
          <span>
            {i.title} <code class="muted">{i.slug}</code>
            {#if i.off}<Badge tone="warn">{t('admin.off')}: {i.off}</Badge>{/if}
          </span>
          <button
            type="button"
            disabled={reason.trim().length < 3}
            onclick={() => act('POST', `content/${i.slug}/${i.off ? 'enable' : 'disable'}`)}
          >
            {t(i.off ? 'admin.switchOn' : 'admin.switchOff')}
          </button>
        </p>
      {/each}
    {/if}

    {#if tab === 'config' && config}
      {#each config.values as c (c.key)}
        <p class="line">
          <span><code>{c.key}</code></span>
          <span class="row">
            {#if typeof c.value === 'boolean'}
              <strong>{c.value ? t('common.yes') : t('common.no')}</strong>
              <button
                type="button"
                disabled={reason.trim().length < 3}
                onclick={() => act('PUT', `config/${c.key}`, { value: !c.value })}
              >
                {t(c.value ? 'admin.switchOff' : 'admin.switchOn')}
              </button>
            {:else}
              <input type="number" min={c.low} max={c.high} bind:value={c.value} aria-label={c.key} />
              <button
                type="button"
                disabled={reason.trim().length < 3}
                onclick={() => act('PUT', `config/${c.key}`, { value: c.value })}
              >
                {t('common.save')}
              </button>
            {/if}
          </span>
        </p>
      {/each}
      <h2>{t('admin.history')}</h2>
      {#each config.history as h, i (i)}
        <p>
          <bdi>{shortDateTime(h.at, i18n.locale)}</bdi> · {h.by} · <code>{h.key}={String(h.value)}</code> · {h.reason}
        </p>
      {/each}
    {/if}

    {#if tab === 'eval' && evaluation}
      <p>{evaluation.date ?? t('admin.noEval')}</p>
      {#each evaluation.metrics as m (m.name)}
        <p class="line">
          <span>{m.name}</span>
          <span>
            {m.value} ({m.threshold}) <Badge tone={m.status === 'PASS' ? 'success' : 'warn'}>
              {m.status}
            </Badge>
          </span>
        </p>
      {/each}
      {#each evaluation.samples as x, n (n)}
        <Card>
          <p dir="auto"><strong>{x.question}</strong></p>
          <p dir="auto">{x.answer}</p>
          <code>{x.outcome}</code>
        </Card>
      {/each}
    {/if}

    {#if tab === 'audit'}
      {#each log as a, n (n)}
        <p>
          <bdi>{shortDateTime(a.at, i18n.locale)}</bdi> · {a.by} ·
          <code>{a.action} {JSON.stringify(a.changes)}</code>
        </p>
      {/each}
    {/if}
  {/if}
</main>

<style>
  .wide {
    max-inline-size: 1100px;
    margin-inline: auto;
    padding: var(--space-4);
  }
  .row,
  .line {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-3);
    align-items: center;
    margin: 0;
  }
  .line {
    justify-content: space-between;
    border-block-end: 1px solid #dbe5fb;
    padding-block: var(--space-2);
  }
  .grid {
    display: grid;
    gap: var(--space-3);
    grid-template-columns: repeat(auto-fill, minmax(230px, 1fr));
  }
  .big {
    font-size: 2rem;
  }
  button:not(:global(.btn)),
  input {
    min-block-size: var(--touch);
    font: inherit;
    border: 1px solid #b9c8e8;
    border-radius: 12px;
    background: #fff;
    padding-inline: var(--space-3);
  }
  [aria-selected='true'] {
    background: var(--c-primary) !important;
    color: #fff;
  }
  pre,
  code {
    white-space: pre-wrap;
    overflow-wrap: anywhere;
  }
</style>
