/// <reference types="@sveltejs/kit" />
/// <reference lib="webworker" />
/** App shell for offline use (D-35). API answers are never stored here: personal data stays in IndexedDB. */
import { version } from '$app/env';
import { assets, immutable } from '$app/manifest';

const sw = globalThis as unknown as ServiceWorkerGlobalScope;
const CACHE = `nour-${version}`;
const SHELL = [
  '/',
  ...new Set([...immutable, ...assets].map((f) => new URL(f.path, sw.location.origin).pathname))
].filter((path) => !path.endsWith('/landing-hero.webp')); // the large picture is only needed online

sw.addEventListener('install', (e) => {
  e.waitUntil(
    caches
      .open(CACHE)
      .then((c) => c.addAll(SHELL))
      .then(() => sw.skipWaiting())
  );
});

sw.addEventListener('activate', (e) => {
  e.waitUntil(
    caches
      .keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
      .then(() => sw.clients.claim())
  );
});

sw.addEventListener('fetch', (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== 'GET' || url.origin !== sw.location.origin || url.pathname.startsWith('/api/'))
    return;
  if (e.request.mode === 'navigate') {
    e.respondWith(fetch(e.request).catch(async () => (await caches.match('/')) ?? Response.error()));
  } else if (SHELL.includes(url.pathname)) {
    e.respondWith(caches.match(url.pathname).then((hit) => hit ?? fetch(e.request)));
  }
});

sw.addEventListener('push', (e) => {
  // The push itself is empty (no names, no reason): the phone shows one fixed line and opens the inbox.
  e.waitUntil(
    sw.registration.showNotification('Noor', {
      body: 'آپ کے لیے ایک اطلاع ہے · You have an update',
      icon: '/favicon.svg',
      tag: 'nour',
      renotify: true, // a repeated reminder sounds again instead of replacing the first one in silence
      data: { link: '/inbox' }
    } as NotificationOptions)
  );
});

sw.addEventListener('notificationclick', (e) => {
  e.notification.close();
  const link = (e.notification.data as { link: string }).link;
  e.waitUntil(sw.clients.openWindow(link.startsWith('/') ? link : '/today'));
});
