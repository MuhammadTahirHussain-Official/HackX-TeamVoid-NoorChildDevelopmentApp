<script lang="ts">
  import type { Snippet } from 'svelte';
  let { title, children }: { title: string; children: Snippet } = $props();
</script>

<main class="auth">
  <img src="/illustrations/mascot.webp" width="344" height="480" alt="" />
  <section class="card glass stack">
    <h1>{title}</h1>
    {@render children()}
  </section>
</main>

<style>
  img {
    block-size: 128px;
    inline-size: auto;
    margin-block-end: -10px;
  }
  .auth {
    display: grid;
    justify-items: center;
    align-content: start;
    padding: var(--space-4);
    min-block-size: 70vh;
  }
  .card {
    inline-size: min(440px, 100%);
    border-radius: var(--radius-lg);
    box-shadow: var(--shadow-card);
    padding: var(--space-5);
  }
</style>
