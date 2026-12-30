self.addEventListener('install', () => self.skipWaiting());

self.addEventListener('activate', event => {
  event.waitUntil(self.clients.claim());
});

// The service worker is a separately served script. Only integer IDs are
// accepted; malformed/old notifications can open the app but not a URL
// supplied by their data. The app resolves the target with its own session.
function messageTarget(data) {
  const valid = id => Number.isInteger(id) && id > 0 && id <= 2147483647;
  if (!valid(data?.chatId) || !valid(data?.messageId)) return null;
  return {chatId:data.chatId,messageId:data.messageId};
}

function handOff(client,target) {
  // Old app builds may not have a message listener yet. An acknowledgement
  // avoids silently focusing a tab that cannot navigate; never reload it.
  return new Promise(resolve => {
    const channel = new MessageChannel();
    const finish = accepted => {
      clearTimeout(timer);
      channel.port1.close();
      resolve(accepted);
    };
    const timer = setTimeout(() => finish(false),400);
    channel.port1.onmessage = event => finish(event.data?.accepted === true);
    try { client.postMessage({type:'messenger_notification_open',target},[channel.port2]); }
    catch { finish(false); }
  });
}

async function openNotification(data) {
  const target = messageTarget(data);
  const url = new URL('/',self.location.origin);
  if (target) url.hash = `message/${target.chatId}/${target.messageId}`;
  const list = await self.clients.matchAll({type:'window',includeUncontrolled:true});
  const appClients = list.filter(client => {
    try {
      const current = new URL(client.url);
      return current.origin === url.origin && current.pathname === '/';
    } catch { return false; }
  }).sort((a,b) => Number(Boolean(b.focused)) - Number(Boolean(a.focused)) ||
    Number(b.visibilityState === 'visible') - Number(a.visibilityState === 'visible'));
  for (const client of appClients.slice(0,3)) {
    try {
      // Do not reload an existing app: it may have an active upload or draft.
      if (target && !await handOff(client,target)) continue;
      await client.focus();
      return;
    } catch { /* the tab may have closed; try another */ }
  }
  await self.clients.openWindow(url.href);
}

self.addEventListener('notificationclick', event => {
  event.notification.close();
  event.waitUntil(openNotification(event.notification.data));
});

// Background push is a deliberately generic, versioned signal. Ignore any
// supplied title, body, URL, sender or chat identity; only the app's own auth
// may reveal messages after the user opens it.
self.addEventListener('push', event => {
  let payload;
  try { payload = event.data?.json(); } catch { return; }
  if (payload?.type !== 'messenger_push_v1') return;
  event.waitUntil(self.registration.showNotification('Messenger', {
    body: 'Новое сообщение',
    tag: 'messenger-background',
    renotify: false,
  }));
});
