import { parseMessagePermalink } from './messagePermalink.js';

// Notifications carry IDs, never a URL, credentials or message contents in
// the navigation payload. The same authenticated locator used for copied
// message links will resolve authorization and thread roots after the click.
export function notificationHash(target) {
  if (!Number.isInteger(target?.chatId) || !Number.isInteger(target?.messageId)) return null;
  const hash = `#message/${target.chatId}/${target.messageId}`;
  return parseMessagePermalink(hash) ? hash : null;
}

export function notificationOptions(body,target) {
  const hash = notificationHash(target);
  return {
    body, silent:true,
    tag:hash ? `messenger-chat-${target.chatId}` : 'messenger-msg',
    ...(hash ? {data:{chatId:target.chatId,messageId:target.messageId}} : {}),
  };
}

export function openNotificationTarget(target,location = window.location) {
  const hash = notificationHash(target);
  if (!hash) return false;
  location.hash = hash;
  return true;
}

export function serviceWorkerNotificationTarget(event,origin = window.location.origin) {
  const message = event?.data;
  if (message?.type !== 'messenger_notification_open' || !notificationHash(message.target)) return null;
  try {
    const source = new URL(event.source?.scriptURL);
    if (source.origin !== origin || source.pathname !== '/sw.js') return null;
  } catch { return null; }
  return {chatId:message.target.chatId,messageId:message.target.messageId};
}
