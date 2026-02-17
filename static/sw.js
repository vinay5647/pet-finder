self.addEventListener('push', function(event) {
  let data = {};
  try { data = event.data.json(); } catch (e) { data = {title: 'Notification', body: event.data.text()}; }
  const title = data.title || 'Notification';
  const options = {
    body: data.body || '',
    data: data,
    badge: '/favicon.ico'
  };
  event.waitUntil(self.registration.showNotification(title, options));
});

self.addEventListener('notificationclick', function(event) {
  event.notification.close();
  const data = event.notification.data || {};
  if (data.chatRoom) {
    const url = '/app';
    event.waitUntil(clients.matchAll({type:'window'}).then( windowClients => {
      for (let i = 0; i < windowClients.length; i++) {
        const client = windowClients[i];
        if (client.url.startsWith(url) && 'focus' in client) return client.focus();
      }
      if (clients.openWindow) return clients.openWindow(url + '?chat=' + data.chatRoom);
    }));
  }
});
