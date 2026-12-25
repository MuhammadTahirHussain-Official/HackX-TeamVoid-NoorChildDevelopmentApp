<script lang="ts">
  import { t } from '$lib/i18n/i18n.svelte';
  import Chip, { type Domain } from '$components/Chip.svelte';
  let { code }: { code: string } = $props();
  const colour: Record<string, Domain> = {
    ENG: 'social',
    COM: 'communication',
    PLY: 'play',
    DLS: 'self_care',
    REG: 'regulation',
    RDG: 'routines',
    OUT: 'motor'
  };
</script>

<Chip domain={colour[code]} label={t(`domain.${code}`)} />
