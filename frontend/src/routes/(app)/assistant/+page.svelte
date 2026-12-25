<script lang="ts">
  /** AI parent assistant (UI_SPEC screen 9). Cards and proposals come from the app's fixed rules, not from a model. */
  import { onMount, tick } from 'svelte';
  import { page } from '$app/state';
  import { allowAi, loadChild, named, rest, type CareCard } from '$lib/care.svelte';
  import { t, type Locale } from '$lib/i18n/i18n.svelte';
  import { speak } from '$lib/speech.svelte';
  import Badge from '$components/Badge.svelte';
  import Button from '$components/Button.svelte';
  import Card from '$components/Card.svelte';
  import EmptyState from '$components/EmptyState.svelte';
  import ReferralCard from '$components/care/ReferralCard.svelte';
  import MicButton from '$components/care/MicButton.svelte';

  interface Message {
    id: string;
    role: 'adult' | 'assistant';
    text: string;
    language: Locale;
    cards: CareCard[];
    proposal: { id: string; rule_code: string; title: string | null; status: string } | null;
    buttons: { chip?: string; label?: string; link?: string }[];
    sources: { slug: string; kind: string; title: string }[];
    banner: 'resting' | 'quota' | null;
    rating: 'up' | 'down' | null;
  }
  interface Pending {
    text: string;
    chip?: string;
    id: string;
    mode: string;
  }

  let child = $state<string | null>(null);
  let conv = $state<string | null>(null);
  let rows = $state<Message[]>([]);
  let draft = $state('');
  let spoken = $state(false);
  let loading = $state(true);
  let needsConsent = $state(false);
  let error = $state<string | null>(null);
  let waiting = $state<Pending | null>(null);
  let busy = $state(false);
  let end: HTMLElement | undefined = $state();

  const CHIPS = [
    { key: 'stuck', chip: 'stuck' },
    { key: 'easier', chip: 'easier' },
    { key: 'today', chip: 'today' },
    { key: 'screens' },
    { key: 'stress', chip: 'distress' }
  ];

  onMount(async () => {
    child = (await loadChild())?.id ?? null;
    if (child) await open();
    loading = false;
    if (conv && page.url.searchParams.get('topic') === 'stuck') await send(t('chat.chip.stuck'), 'stuck');
  });

  async function open() {
    const mine = await rest<{ id: string }[]>('GET', `/me/conversations?child_id=${child}`);
    error = mine.error;
    if (mine.data?.[0]) {
      conv = mine.data[0].id;
      const old = await rest<Message[]>('GET', `/conversations/${conv}/messages`);
      rows = old.data ?? [];
      await down();
    } else if (!mine.error) await fresh();
  }
  async function fresh() {
    const r = await rest<{ id: string }>('POST', `/children/${child}/conversations`);
    needsConsent = r.status === 403 && r.problem?.code === 'consent_required';
    if (!needsConsent) error = r.error;
    if (r.data) {
      conv = r.data.id;
      rows = [];
    }
  }
  async function agree() {
    error = await allowAi();
    if (!error) await fresh();
  }

  async function send(text: string, chip?: string) {
    if (!text.trim() || busy) return;
    waiting = {
      text: text.trim(),
      chip,
      id: crypto.randomUUID(),
      mode: spoken ? 'voice_transcript' : 'text'
    };
    draft = '';
    spoken = false;
    await deliver();
  }
  /** Also used by "Try again": the same id never creates a second answer. */
  async function deliver() {
    if (!waiting) return;
    busy = true;
    error = null;
    await down();
    const { text, chip, id, mode } = waiting;
    const body = { text, client_message_id: id, input_mode: mode, ...(chip ? { chip } : {}) };
    const r = await rest<Message>('POST', `/conversations/${conv}/messages`, body);
    busy = false;
    if (r.status === 403 && r.problem?.code === 'consent_required') needsConsent = true;
    error = r.error;
    if (r.data) {
      const asked = { role: 'adult' as const, text, language: r.data.language, cards: [], proposal: null };
      rows.push({ ...asked, id, buttons: [], sources: [], banner: null, rating: null }, r.data);
      waiting = null;
    }
    await down();
  }
  async function down() {
    await tick();
    end?.scrollIntoView({ block: 'end' });
  }
  async function decide(m: Message, accept: boolean) {
    const r = await rest<{ status: string }>('POST', `/proposals/${m.proposal!.id}/decision`, { accept });
    error = r.error;
    if (r.data) m.proposal!.status = r.data.status;
  }
  async function rate(m: Message, rating: 'up' | 'down') {
    const r = await rest('POST', `/messages/${m.id}/feedback`, { rating });
    if (!r.error) m.rating = rating;
  }
  async function clear() {
    if (conv && rows.length) await rest('DELETE', `/conversations/${conv}`);
    await fresh();
  }
  const href = (link: string) =>
    link.startsWith('checkin:') ? `/checkin?topic=${link.slice(8)}` : `/${link}`;
  const linkText = (link: string) => t(`chat.link.${link.split(':')[0]}`);
</script>

<div class="page stack" data-testid="assistant">
  <header class="hello" class:small={rows.length > 0}>
    <img src="/illustrations/mascot.webp" width="344" height="480" alt="" />
    <h1>{t('nav.assistant')}</h1>
    <p class="muted">{t('chat.private')} · {t('chat.notMedical')}</p>
  </header>

  {#if loading}
    <p aria-busy="true" class="muted">{t('common.loading')}</p>
  {:else if !child}
    <EmptyState title={t('today.noChild')} />
  {:else if needsConsent}
    <Card>
      <h2>{t('consent.ai_assistant.title')}</h2>
      <p>{t('chat.consent')}</p>
      <p><a href="/privacy">{t('privacy.open')}</a></p>
      <Button onclick={agree} data-testid="chat-agree">{t('chat.agree')}</Button>
    </Card>
  {:else}
    <section class="stack log" aria-live="polite" aria-label={t('nav.assistant')}>
      <div class="bubble"><p>{t('chat.hello')}</p></div>
      {#each rows as m (m.id)}
        {#if m.role === 'adult'}
          <div class="bubble mine" dir="auto"><p>{m.text}</p></div>
        {:else}
          <div class="stack" data-testid="reply" lang={m.language}>
            {#if m.banner}<p role="status"><Badge tone="warn">{t(`chat.banner.${m.banner}`)}</Badge></p>{/if}
            {#each m.cards as card (card.key)}<ReferralCard {card} />{/each}
            {#if m.text}
              <div class="bubble" dir="auto">
                <p>{m.text}</p>
                {#if m.sources.length}
                  <p class="muted small">
                    {t('chat.from')}: {m.sources.map((s) => named(s.title)).join(' · ')}
                  </p>
                {/if}
                <p class="row tools">
                  <button
                    type="button"
                    aria-label={t('readAloud.label')}
                    onclick={() => speak(m.text, { lang: m.language })}
                  >
                    🔊
                  </button>
                  <button
                    type="button"
                    aria-label={t('chat.good')}
                    aria-pressed={m.rating === 'up'}
                    onclick={() => rate(m, 'up')}
                  >
                    👍
                  </button>
                  <button
                    type="button"
                    aria-label={t('chat.bad')}
                    aria-pressed={m.rating === 'down'}
                    onclick={() => rate(m, 'down')}
                  >
                    👎
                  </button>
                </p>
              </div>
            {/if}
            {#if m.proposal}
              <div class="proposal stack" data-testid="chat-proposal">
                <strong>
                  {m.proposal.title ? t('chat.swap', { title: named(m.proposal.title) }) : t('chat.light')}
                </strong>
                {#if m.proposal.status === 'open'}
                  <p class="row">
                    <Button onclick={() => decide(m, true)}>{t('common.yes')}</Button>
                    <Button variant="ghost" onclick={() => decide(m, false)}>{t('common.no')}</Button>
                  </p>
                {:else}
                  <p role="status">{t(m.proposal.status === 'accepted' ? 'chat.changed' : 'chat.kept')}</p>
                {/if}
              </div>
            {/if}
            {#if m.buttons.length}
              <p class="row">
                {#each m.buttons as b (b.chip ?? b.link)}
                  {#if b.link}
                    <a class="chip" href={href(b.link)}>{linkText(b.link)}</a>
                  {:else}
                    {@const label = b.label ?? t(`chat.chip.${b.chip}`)}
                    <button type="button" class="chip" disabled={busy} onclick={() => send(label, b.chip)}>
                      {label}
                    </button>
                  {/if}
                {/each}
              </p>
            {/if}
          </div>
        {/if}
      {/each}
      {#if waiting}
        <div class="bubble mine" dir="auto"><p>{waiting.text}</p></div>
        {#if busy}<p class="muted" role="status">{t('chat.typing')}</p>{/if}
      {/if}
      {#if error}
        <p role="alert">{error}</p>
        {#if waiting && !busy}<Button variant="ghost" onclick={deliver}>{t('common.retry')}</Button>{/if}
      {/if}
      <div bind:this={end} class="end"></div>
    </section>

    <p class="row chips">
      {#each CHIPS as c (c.key)}
        <button
          type="button"
          class="chip"
          disabled={busy}
          onclick={() => send(t(`chat.chip.${c.key}`), c.chip)}
        >
          {t(`chat.chip.${c.key}`)}
        </button>
      {/each}
    </p>
    <form
      class="row ask glass"
      onsubmit={(e) => {
        e.preventDefault();
        void send(draft);
      }}
    >
      <textarea
        id="chat-text"
        aria-label={t('chat.placeholder')}
        dir="auto"
        rows="2"
        maxlength="1000"
        placeholder={t('chat.placeholder')}
        bind:value={draft}></textarea>
      <MicButton
        childId={child}
        ontext={(text) => {
          draft = text;
          spoken = true;
        }}
      />
      <Button type="submit" disabled={busy || !draft.trim()} data-testid="chat-send">{t('chat.send')}</Button>
    </form>
    {#if rows.length}<button type="button" class="link" onclick={clear}>{t('chat.clear')}</button>{/if}
  {/if}
</div>

<style>
  .row {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
    align-items: center;
    margin: 0;
  }
  .hello {
    text-align: center;
  }
  .hello img {
    block-size: 168px;
    inline-size: auto;
  }
  .hello h1,
  .hello p {
    margin: 0;
  }
  .hello p {
    font-size: 0.85rem;
  }
  .hello.small {
    display: grid;
    grid-template-columns: auto 1fr;
    column-gap: var(--space-3);
    text-align: start;
  }
  .hello.small img {
    grid-row: span 2;
    block-size: 60px;
  }
  .chips {
    flex-wrap: nowrap;
    overflow-x: auto;
    padding-block: var(--space-1);
    scrollbar-width: none;
  }
  .chips .chip {
    flex: none;
  }
  .bubble {
    background: var(--c-primary-50);
    border-radius: var(--radius-lg);
    border-end-start-radius: 4px;
    padding: var(--space-3) var(--space-4);
    max-inline-size: 90%;
    justify-self: start;
  }
  .bubble p {
    margin: 0;
    white-space: pre-line;
  }
  .mine {
    background: var(--c-primary);
    color: #fff;
    margin-inline-start: auto;
    border-end-start-radius: var(--radius-lg);
    border-end-end-radius: 4px;
  }
  .small {
    font-size: 0.85rem;
  }
  .proposal {
    border: 2px solid var(--c-accent);
    border-radius: var(--radius-lg);
    padding: var(--space-4);
    background: #fffbea;
  }
  .tools button {
    min-inline-size: var(--touch);
    min-block-size: var(--touch);
    border: 0;
    border-radius: 50%;
    background: transparent;
    cursor: pointer;
  }
  .tools [aria-pressed='true'] {
    background: #fff;
  }
  .chip {
    min-block-size: var(--touch);
    display: inline-flex;
    align-items: center;
    padding-inline: var(--space-4);
    border: 1px solid #cfdcf7;
    border-radius: 999px;
    background: #fff;
    color: var(--c-primary-700);
    font: inherit;
    text-decoration: none;
    cursor: pointer;
  }
  .ask {
    border: 1px solid var(--c-line);
    box-shadow: var(--shadow-card);
    flex-wrap: nowrap;
    padding: var(--space-2);
    border-radius: var(--radius-lg);
    position: sticky;
    inset-block-end: calc(72px + env(safe-area-inset-bottom));
  }
  textarea {
    flex: 1;
    min-inline-size: 0;
    font: inherit;
    border: 0;
    border-radius: 12px;
    padding: var(--space-2);
    resize: none;
  }
  .link {
    background: none;
    border: 0;
    color: var(--c-primary);
    text-decoration: underline;
    min-block-size: var(--touch);
    font: inherit;
    cursor: pointer;
  }
  .end {
    scroll-margin-block-end: 220px;
  }
</style>
