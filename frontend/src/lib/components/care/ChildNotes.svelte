<script lang="ts">
  /** What Noor learned by itself. The next plans use it: nothing is asked, a wrong line can be removed. */
  import { onMount } from 'svelte';
  import { rest } from '$lib/care.svelte';
  import { i18n, t } from '$lib/i18n/i18n.svelte';
  import { labels, type Questionnaire } from '$lib/intake';
  import Card from '$components/Card.svelte';
  type Note = { id: string; kind: 'need' | 'likes' | 'time'; value: string; private: boolean };
  let { cid, n }: { cid: string; n: Questionnaire | null } = $props();
  const CODES = { need: 'L.top_concerns', likes: 'L.interests' };
  let notes = $state<Note[]>([]);
  let busy = $state(false);
  let error = $state<string | null>(null);

  async function load() {
    notes = (await rest<{ notes: Note[] }>('GET', `/children/${cid}/notes`)).data?.notes ?? [];
  }
  onMount(load);

  const label = ({ kind, value }: Note) =>
    kind === 'time'
      ? t(`notes.time.${value}`)
      : ((n && labels(n, CODES[kind], [value], i18n.locale)[0]) ?? value);

  async function remove(id: string) {
    busy = true;
    const r = await rest('DELETE', `/child-notes/${id}`);
    error = r.status === 404 ? null : r.error; // 404: the other parent already removed it
    await load();
    busy = false;
  }
</script>

{#if notes.length}
  <Card>
    <div class="stack" data-testid="child-notes">
      <h2>{t('notes.title')}</h2>
      <p>{t('notes.intro.auto')}</p>
      <ul>
        {#each notes as note (note.id)}
          <li data-testid="note-{note.kind}">
            <span>
              {t(`notes.${note.kind}`)}: <strong>{label(note)}</strong>
              {#if note.private}<small class="muted">({t('notes.private')})</small>{/if}
            </span>
            <button type="button" disabled={busy} onclick={() => remove(note.id)} data-testid="note-remove">
              {t('notes.remove')}
            </button>
          </li>
        {/each}
      </ul>
      {#if error}<p role="alert">{error}</p>{/if}
      <p class="muted">{t('notes.how')}</p>
    </div>
  </Card>
{/if}

<style>
  ul {
    margin: 0;
    padding: 0;
    list-style: none;
  }
  li {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    column-gap: var(--space-3);
  }
  button {
    min-height: 44px;
    padding: 0;
    border: 0;
    background: none;
    color: var(--c-primary);
    font: inherit;
    font-size: 0.85rem;
    cursor: pointer;
  }
  p {
    margin: 0;
  }
</style>
