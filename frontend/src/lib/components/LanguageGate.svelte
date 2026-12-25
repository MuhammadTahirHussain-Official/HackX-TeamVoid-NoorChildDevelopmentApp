<script lang="ts">
  /** First visit asks for the language before anything else (UI_SPEC screen 1). */
  import { LANGUAGE_NAMES, LOCALES, setLocale, type Locale } from '$lib/i18n/i18n.svelte';
  async function pick(l: Locale) {
    await setLocale(l);
  }
</script>

<div class="gate" role="dialog" aria-modal="true" aria-labelledby="lg-title">
  <div class="box glass">
    <p class="logo" aria-hidden="true">نور · Noor</p>
    <h1 id="lg-title">
      <span lang="ur" dir="rtl">اپنی زبان منتخب کریں</span><br />
      <span lang="en">Choose your language</span>
    </h1>
    {#each LOCALES as l (l)}
      <button type="button" lang={l} dir={l === 'ur' ? 'rtl' : 'ltr'} onclick={() => pick(l)}>
        {LANGUAGE_NAMES[l]}
      </button>
    {/each}
  </div>
</div>

<style>
  .gate {
    position: fixed;
    inset: 0;
    display: grid;
    place-items: center;
    background: var(--bg-gradient);
    z-index: 100;
    padding: var(--space-4);
  }
  .box {
    inline-size: min(420px, 100%);
    border-radius: var(--radius-lg);
    box-shadow: var(--shadow-card);
    padding: var(--space-5);
    display: grid;
    gap: var(--space-3);
    text-align: center;
  }
  .logo {
    font-size: 1.6rem;
    font-weight: 800;
    color: var(--c-primary-700);
    margin: 0;
  }
  h1 {
    font-size: 1.2rem;
  }
  h1 span[lang='ur'] {
    font-family: var(--font-urdu);
  }
  button {
    min-block-size: 56px;
    border-radius: var(--radius-md);
    border: 2px solid var(--c-primary);
    background: #fff;
    color: var(--c-primary-700);
    font-size: 1.15rem;
    font-weight: 700;
    cursor: pointer;
  }
  button[lang='ur'] {
    font-family: var(--font-urdu);
    font-size: 1.3rem;
  }
</style>
