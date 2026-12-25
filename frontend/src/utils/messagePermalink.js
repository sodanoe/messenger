const MAX_ID = 2147483647;
const validId = id => Number.isInteger(id) && id > 0 && id <= MAX_ID;

export function parseMessagePermalink(hash) {
  const match = /^#message\/([1-9]\d{0,9})\/([1-9]\d{0,9})$/.exec(hash);
  if (!match || match[0] !== hash) return null;
  const chatId = Number(match[1]), messageId = Number(match[2]);
  return validId(chatId) && validId(messageId) ? {chatId, messageId} : null;
}

export function messagePermalink(chatId, messageId, origin = window.location.origin) {
  if (!validId(chatId) || !validId(messageId)) throw new Error('Invalid message link');
  const url = new URL('/', origin);
  url.hash = `message/${chatId}/${messageId}`;
  return url.href;
}
