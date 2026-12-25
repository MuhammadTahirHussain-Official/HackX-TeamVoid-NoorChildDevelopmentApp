<script lang="ts">
  import { untrack } from 'svelte';
  import { api, asProblem, type Schemas } from '$lib/api/client';
  import { problemMessage } from '$lib/errors';
  import { i18n, t } from '$lib/i18n/i18n.svelte';
  import Avatar from '$components/Avatar.svelte';
  import Button from '$components/Button.svelte';
  import Field from '$components/Field.svelte';
  /** With `child`, the same form changes the first answers (the Back button of the setup). */
  let {
    hid,
    child,
    oncreated
  }: { hid: string; child?: Schemas['ChildOut'] | null; oncreated: (c: Schemas['ChildOut']) => void } =
    $props();
  const first = untrack(() => child);

  const AVATARS: Schemas['ChildIn']['avatar_code'][] = Array.from(
    { length: 12 },
    (_, i) => `avatar-${String(i + 1).padStart(2, '0')}`
  ) as never[];
  const thisYear = new Date().getFullYear();
  const years = Array.from({ length: 8 }, (_, i) => thisYear - i);
  const months = $derived(
    Array.from({ length: 12 }, (_, i) =>
      new Intl.DateTimeFormat(i18n.locale === 'ur' ? 'ur' : 'en', { month: 'long' }).format(
        new Date(2024, i, 15)
      )
    )
  );
  let nickname = $state(first?.nickname ?? '');
  let month = $state(first?.birth_month ?? 1);
  let year = $state(first?.birth_year ?? thisYear - 3);
  let avatar = $state((first?.avatar_code ?? 'avatar-01') as Schemas['ChildIn']['avatar_code']);
  let error = $state<string | null>(null);
  let busy = $state(false);

  async function submit(e: SubmitEvent) {
    e.preventDefault();
    busy = true;
    error = null;
    const body = { nickname: nickname.trim(), birth_month: month, birth_year: year, avatar_code: avatar };
    const res = first
      ? await api.PATCH('/api/v1/children/{cid}', {
          params: { path: { cid: first.id }, header: { 'If-Match': `"${first.row_version}"` } },
          body
        })
      : await api.POST('/api/v1/households/{hid}/children', { params: { path: { hid } }, body });
    busy = false;
    if (res.data) oncreated(res.data);
    else error = problemMessage(asProblem(res.error, res.response.status));
  }
</script>

<form class="stack" onsubmit={submit} data-testid="create-child">
  <h1>{t(first ? 'setup.child.edit' : 'child.create.title')}</h1>
  <p>{t('child.create.intro')}</p>
  <p class="muted">{t('child.create.demo')}</p>
  <Field
    label={t('child.nickname')}
    bind:value={nickname}
    required
    maxlength={30}
    autocomplete="off"
    data-testid="child-nickname"
  />
  <div class="two">
    <div>
      <label for="bm">{t('child.birth_month')}</label>
      <select id="bm" bind:value={month} data-testid="birth-month">
        {#each months as m, i (i)}<option value={i + 1}>{m}</option>{/each}
      </select>
    </div>
    <div>
      <label for="by">{t('child.birth_year')}</label>
      <select id="by" bind:value={year} data-testid="birth-year">
        {#each years as y (y)}<option value={y}>{y}</option>{/each}
      </select>
    </div>
  </div>
  <fieldset>
    <legend>{t('child.avatar')}</legend>
    {#each AVATARS as a, i (a)}
      <label class="pick" class:on={avatar === a}>
        <input type="radio" name="avatar" value={a} bind:group={avatar} class="hidden" />
        <Avatar name={t('child.avatar.option', { n: i + 1 })} avatar={a} size={52} />
      </label>
    {/each}
  </fieldset>
  {#if error}<p class="err" role="alert">{error}</p>{/if}
  <Button type="submit" variant="accent" block disabled={busy} data-testid="child-submit">
    {t('common.next')}
  </Button>
</form>

<style>
  .two {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: var(--space-3);
  }
  select {
    inline-size: 100%;
  }
  fieldset {
    border: 0;
    margin: 0;
    padding: 0;
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
  }
  .pick {
    position: relative;
    border: 3px solid transparent;
    border-radius: 50%;
    cursor: pointer;
    display: inline-flex;
  }
  .hidden {
    position: absolute;
    inset: 0;
    opacity: 0;
    cursor: pointer;
  }
  .on {
    border-color: var(--c-primary);
  }
  .pick:focus-within {
    outline: 3px solid var(--c-accent, #f57c00);
  }
  .err {
    color: var(--c-urgent);
  }
</style>
