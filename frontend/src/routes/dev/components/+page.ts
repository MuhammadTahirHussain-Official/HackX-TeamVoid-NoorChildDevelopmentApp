import { dev } from '$app/env';
import { error } from '@sveltejs/kit';

export function load(): Record<string, never> {
  if (!dev && import.meta.env.VITE_ENABLE_DEV_ROUTES !== 'true') error(404, 'Not found');
  return {};
}
