<script lang="ts">
  import { t } from '$lib/i18n/i18n.svelte';
  import Button from '$components/Button.svelte';
  const facts = ['landing.fact.free', 'landing.fact.languages', 'landing.fact.private'];
</script>

<main>
  <section class="hero">
    <img
      class="scene"
      src="/illustrations/landing-hero-600.webp"
      srcset="/illustrations/landing-hero-600.webp 600w, /illustrations/landing-hero.webp 1200w"
      sizes="(min-width: 800px) 760px, 100vw"
      width="1200"
      height="800"
      alt={t('landing.art.label')}
      fetchpriority="high"
    />
    <div class="copy">
      <h1>{t('landing.headline')}</h1>
      <p class="lead">{t('landing.copy')}</p>
      <div class="cta">
        <Button variant="primary" href="/register">{t('landing.cta')}</Button>
        <Button variant="ghost" href="/login">{t('auth.login.title')}</Button>
      </div>
      <p class="muted facts">{facts.map((f) => t(f)).join(' · ')}</p>
    </div>
  </section>
  <div class="rest">
    <p class="note" role="note">
      {t('safety.disclaimer')}
      <a href="/urgent-signs">{t('safety.urgent.title')}</a>
    </p>
    <details>
      <summary>{t('landing.about.title')}</summary>
      <p id="about">{t('landing.about.body')}</p>
      <p id="contact">{t('landing.contact.body')}</p>
    </details>
  </div>
</main>

<style>
  .scene {
    display: block;
    inline-size: 100%;
    block-size: auto;
    mask-image: linear-gradient(#0000, #000 14%, #000 68%, #0000);
  }
  .copy {
    position: relative;
    margin-block-start: -28px;
    padding-inline: var(--space-5);
    text-align: center;
  }
  h1 {
    font-size: clamp(1.9rem, 7vw, 3rem);
    text-wrap: balance;
  }
  .lead {
    font-size: 1.1rem;
    text-wrap: balance;
  }
  .cta {
    display: grid;
    gap: var(--space-3);
    margin-block: var(--space-5) var(--space-4);
  }
  .facts {
    font-size: 0.9rem;
  }
  .rest {
    max-inline-size: 640px;
    margin-inline: auto;
    padding: var(--space-5);
    text-align: center;
  }
  .note {
    font-size: 0.95rem;
  }
  summary {
    min-block-size: var(--touch);
    align-content: center;
    font-weight: 600;
    cursor: pointer;
  }
  @media (min-width: 800px) {
    .hero {
      position: relative;
      display: flex;
      align-items: center;
      min-block-size: min(560px, 74vh);
      max-inline-size: 1200px;
      margin-inline: auto;
    }
    .scene {
      position: absolute;
      inset-block: 0;
      inset-inline-end: 0;
      inline-size: 66%;
      block-size: 100%;
      object-fit: cover;
      mask-image:
        linear-gradient(to right, #0000, #000 38%, #000 88%, #0000),
        linear-gradient(#0000, #000 12%, #000 84%, #0000);
      mask-composite: intersect;
    }
    :global([dir='rtl']) .scene {
      transform: scaleX(-1);
    }
    .copy {
      inline-size: 46%;
      margin: 0;
      text-align: start;
    }
    .cta {
      display: flex;
    }
  }
</style>
