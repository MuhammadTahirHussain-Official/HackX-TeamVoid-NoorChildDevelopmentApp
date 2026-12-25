<script lang="ts">
  import Avatar from './Avatar.svelte';
  let { people, size = 28 }: { people: { name: string; avatar?: string | null }[]; size?: number } = $props();
</script>

<span class="stack" aria-label={people.map((p) => p.name).join(', ')}>
  {#each people as p, i (i)}<Avatar name={p.name} avatar={p.avatar ?? null} {size} />{/each}
</span>

<style>
  .stack {
    display: inline-flex;
  }
  .stack :global(.avatar + .avatar) {
    box-shadow: 0 0 0 2px #fff;
    margin-inline-start: -8px;
  }
</style>
