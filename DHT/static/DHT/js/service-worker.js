"use strict";

self.addEventListener("install", () => {
    self.skipWaiting();
});

self.addEventListener("activate", event => {
    event.waitUntil(self.clients.claim());
});

// Network-only: let the browser fetch every request normally; no offline cache of private data.
self.addEventListener("fetch", () => {});

self.addEventListener("push", event => {
    let data = {};
    try {
        data = event.data ? event.data.json() : {};
    } catch (error) {
        data = { title: "ColdChain — Alerte", body: event.data ? event.data.text() : "Alerte de température ColdChain." };
    }
    const title = data.title || "ColdChain — Alerte";
    const options = {
        body: data.body || "Alerte de température ColdChain. Consultez le tableau de bord.",
        tag: data.tag || "coldchain-alert",
        renotify: true,
        requireInteraction: Boolean(data.requireInteraction),
        vibrate: [600, 200, 600, 200, 1200],
        icon: "/static/DHT/images/icon-192.png",
        badge: "/static/DHT/images/icon-192.png",
        data: { url: data.url || "/alerts/" },
        silent: false
    };
    event.waitUntil(self.registration.showNotification(title, options));
});

self.addEventListener("notificationclick", event => {
    event.notification.close();
    const target = new URL((event.notification.data && event.notification.data.url) || "/alerts/", self.location.origin).href;
    event.waitUntil((async () => {
        const windows = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
        for (const client of windows) {
            if ("focus" in client) {
                await client.focus();
                if ("navigate" in client) await client.navigate(target);
                return;
            }
        }
        await self.clients.openWindow(target);
    })());
});
