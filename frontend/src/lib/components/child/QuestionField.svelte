<script lang="ts">
  import { i18n, t } from '$lib/i18n/i18n.svelte';
  import { optionsOf, type Question, type Questionnaire } from '$lib/intake';
  let {
    q,
    n,
    value,
    onanswer
  }: { q: Question; n: Questionnaire; value: unknown; onanswer: (v: unknown) => void } = $props();
  const opts = $derived(optionsOf(q, n));
  const multi = $derived<unknown[]>(Array.isArray(value) ? value : (q.default ?? []));
  const uid = $props.id();

  function toggle(v: string | number, on: boolean) {
    onanswer(on ? [...multi, v] : multi.filter((x) => x !== v));
  }
  function number(raw: string) {
    const v = Number.parseInt(raw, 10);
    if (Number.isFinite(v)) onanswer(Math.min(q.max ?? v, Math.max(q.min ?? v, v)));
  }
</script>

<fieldset data-testid="q-{q.code}">
  <legend>
    {q[i18n.locale]}
    {#if q.required}<span class="tag">{t('intake.required')}</span>{/if}
    {#if q.private}<span class="tag">{t('intake.private')}</span>{/if}
  </legend>
  {#if q.type === 'single' || q.type === 'level'}
    {#each opts as o (o.value)}
      <label class="opt">
        <input
          type="radio"
          name="{uid}-{q.code}"
          value={o.value}
          checked={value === o.value}
          onchange={() => onanswer(o.value)}
        />
        {o[i18n.locale]}
      </label>
    {/each}
  {:else if q.type === 'multi'}
    {#each opts as o (o.value)}
      <label class="opt">
        <input
          type="checkbox"
          value={o.value}
          checked={multi.includes(o.value)}
          onchange={(e) => toggle(o.value, e.currentTarget.checked)}
        />
        {o[i18n.locale]}
      </label>
    {/each}
  {:else if q.type === 'time'}
    <input
      type="time"
      step="900"
      aria-label={q[i18n.locale]}
      value={(value as string) ?? ''}
      onchange={(e) => e.currentTarget.value && onanswer(e.currentTarget.value)}
    />
  {:else if q.type === 'number'}
    <input
      type="number"
      inputmode="numeric"
      min={q.min}
      max={q.max}
      aria-label={q[i18n.locale]}
      value={typeof value === 'number' ? value : ''}
      onchange={(e) => number(e.currentTarget.value)}
    />
  {:else}
    <textarea
      rows="3"
      maxlength={q.max ?? 500}
      aria-label={q[i18n.locale]}
      value={(value as string) ?? ''}
      onchange={(e) => onanswer(e.currentTarget.value)}></textarea>
  {/if}
</fieldset>

<style>
  fieldset {
    border: 0;
    margin: 0;
    padding: 0;
    display: grid;
    gap: var(--space-1);
    min-inline-size: 0;
  }
  legend {
    font-weight: 600;
    padding: 0;
    margin-block-end: var(--space-2);
  }
  .tag {
    font-size: 0.75rem;
    font-weight: 600;
    color: var(--c-primary);
    background: var(--c-primary-50);
    border-radius: 6px;
    padding: 2px 8px;
  }
  .opt {
    display: flex;
    align-items: center;
    gap: var(--space-3);
    min-block-size: var(--touch);
    font-weight: 400;
    cursor: pointer;
  }
  .opt input {
    flex: none;
  }
  textarea,
  input[type='time'],
  input[type='number'] {
    inline-size: 100%;
  }
</style>
