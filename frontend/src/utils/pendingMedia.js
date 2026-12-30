export const MAX_ALBUM_IMAGES = 10;
export const pendingMediaItems = value => Array.isArray(value) ? value : value ? [value] : [];
export const packPendingMedia = items => items.length > 1 ? items : items[0] ?? null;
export const mediaReference = value => {
  const ids = pendingMediaItems(value).map(item => item.id);
  return ids.length > 1 ? ids : ids[0] ?? null;
};
export const requestMedia = request => request?.media_ids ?? request?.media_id ?? null;
export const mediaWire = reference => Array.isArray(reference) ? {media_ids:reference} : {media_id:reference ?? null};
export const sameMediaReference = (a,b) => JSON.stringify(a ?? null) === JSON.stringify(b ?? null);
export const samePendingMedia = (a,b) => sameMediaReference(mediaReference(a),mediaReference(b));
export const removeMediaItem = (value,id) => id == null ? null : packPendingMedia(pendingMediaItems(value).filter(item=>item.id!==id));
export const isPendingImage = item => item.image ?? Boolean(item.url && !item.url.endsWith('.bin'));
