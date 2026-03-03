/* Service worker for Web Push notifications */

self.addEventListener("push", (event) => {
  let data = { title: "Claude Code", body: "Needs your attention", url: "/", session_id: "" };
  try {
    data = event.data.json();
  } catch (e) {
    // Use defaults
  }

  const sessionId = data.session_id || "";
  const tag = sessionId ? "claude-remote-" + sessionId : "claude-remote";

  event.waitUntil(
    self.registration.showNotification(data.title, {
      body: data.body,
      icon: "data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'><text y='.9em' font-size='90'>🤖</text></svg>",
      badge: "data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'><text y='.9em' font-size='90'>⚡</text></svg>",
      data: { url: data.url, session_id: sessionId },
      requireInteraction: true,
      tag: tag,
    })
  );
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const url = event.notification.data?.url || "/";
  const sessionId = event.notification.data?.session_id || "";

  // Build target URL with session param if available
  let targetUrl = url;
  if (sessionId) {
    const sep = url.includes("?") ? "&" : "?";
    targetUrl = url + sep + "session=" + encodeURIComponent(sessionId);
  }

  event.waitUntil(
    clients.matchAll({ type: "window" }).then((clientList) => {
      // Focus existing tab if one is open to the ttyd URL
      for (const client of clientList) {
        if (client.url.includes(new URL(url).host) && "focus" in client) {
          // Navigate existing tab to the session-specific URL
          if (sessionId && "navigate" in client) {
            client.navigate(targetUrl);
          }
          return client.focus();
        }
      }
      // Otherwise open new tab
      return clients.openWindow(targetUrl);
    })
  );
});
