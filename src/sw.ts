/// <reference lib="webworker" />
// Service worker: offline app shell (NFR-1, NFR-3), cached read-only API
// lists for offline viewing, and owner push alerts (FR-N1).
import { precacheAndRoute, cleanupOutdatedCaches, createHandlerBoundToURL } from 'workbox-precaching';
import { NavigationRoute, registerRoute } from 'workbox-routing';
import { NetworkFirst } from 'workbox-strategies';

declare const self: ServiceWorkerGlobalScope;

precacheAndRoute(self.__WB_MANIFEST);
cleanupOutdatedCaches();
registerRoute(new NavigationRoute(createHandlerBoundToURL('/index.html')));

// Last-loaded lists stay readable offline. Writes always need the network.
// Location data is never cached on the device.
const CACHEABLE = /\/rest\/v1\/(hire_summary|vehicles|clients|payments|vehicle_rates)\b/;
registerRoute(
  ({ url, request }) => request.method === 'GET' && CACHEABLE.test(url.pathname),
  new NetworkFirst({ cacheName: 'api-lists', networkTimeoutSeconds: 4 }),
);

self.addEventListener('message', (event) => {
  if (event.data === 'clear-api-cache') event.waitUntil(caches.delete('api-lists'));
  if (event.data === 'SKIP_WAITING') self.skipWaiting();
});

self.addEventListener('push', (event) => {
  const data = (() => {
    try { return event.data?.json() ?? {}; } catch { return { body: event.data?.text() }; }
  })();
  event.waitUntil(
    self.registration.showNotification(data.title ?? 'Fleet alert', {
      body: data.body ?? '',
      tag: data.tag ?? undefined,
      icon: '/icon-192.png',
      badge: '/icon-192.png',
      requireInteraction: true,
      data: { url: data.url ?? '/' },
    }),
  );
});

self.addEventListener('notificationclick', (event) => {
  event.notification.close();
  const url = (event.notification.data as { url?: string })?.url ?? '/';
  event.waitUntil(
    self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then((list) => {
      const open = list.find((c) => 'focus' in c) as WindowClient | undefined;
      if (open) return open.navigate(url).then((c) => c?.focus());
      return self.clients.openWindow(url);
    }),
  );
});
