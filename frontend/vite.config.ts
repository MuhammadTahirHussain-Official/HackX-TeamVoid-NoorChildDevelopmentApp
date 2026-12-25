import adapter from '@sveltejs/adapter-static';
import { sveltekit } from '@sveltejs/kit/vite';
import { svelteTesting } from '@testing-library/svelte/vite';
import { defineConfig } from 'vitest/config';

const apiTarget = process.env.VITE_API_PROXY ?? 'http://localhost:8000';

export default defineConfig({
  plugins: [
    sveltekit({
      adapter: adapter({ fallback: 'index.html', strict: false }),
      alias: { $lib: 'src/lib', '$lib/*': 'src/lib/*', $components: 'src/lib/components', '$components/*': 'src/lib/components/*' },
      csp: {
        mode: 'hash',
        directives: {
          'default-src': ['self'],
          'script-src': ['self'],
          'style-src': ['self', 'unsafe-inline'],
          'img-src': ['self', 'data:', 'https://i.ytimg.com'],
          'font-src': ['self'],
          'frame-src': ['https://www.youtube-nocookie.com'],
          'connect-src': ['self'],
          'object-src': ['none'],
          'base-uri': ['none'],
          'form-action': ['self']
        }
      }
    }),
    svelteTesting()
  ],
  server: { port: 5173, strictPort: true, watch: { usePolling: process.env.VITE_POLL === '1', interval: 500 }, proxy: { '/api': { target: apiTarget, changeOrigin: false } } },
  preview: { port: 4173, proxy: { '/api': { target: apiTarget } } },
  build: { target: 'es2020', sourcemap: false },
  test: {
    environment: 'jsdom',
    include: ['src/**/*.test.ts'],
    setupFiles: ['src/test-setup.ts'],
    coverage: {
      provider: 'v8',
      include: ['src/lib/**/*.{ts,svelte}'],
      exclude: ['src/lib/api/schema.d.ts', 'src/lib/**/*.test.ts'],
      thresholds: { lines: 70 }
    }
  }
});
