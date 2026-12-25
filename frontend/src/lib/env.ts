import { dev } from '$app/env';

/** Build-time flag: non-production builds show "Sample — awaiting clinical review" badges. */
export const isProductionBuild = import.meta.env.VITE_APP_ENV === 'pilot';
export const showSampleBadges = !isProductionBuild;
export const isDev = dev;
