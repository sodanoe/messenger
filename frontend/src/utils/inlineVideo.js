// Attachments remain opaque downloads on the server. Only these two bounded,
// explicitly opened containers can be passed to the browser's media decoder.
export const MAX_INLINE_VIDEO_BYTES = 20 * 1024 * 1024;
const PRIVATE_FILE = /^\/media\/\d{4}\/\d{2}\/\d{2}\/[a-f0-9]{32}\.bin$/;

export function inlineVideoType(attachment) {
  if (!attachment || typeof attachment.name !== 'string' || typeof attachment.url !== 'string' ||
      !PRIVATE_FILE.test(attachment.url) || !Number.isSafeInteger(attachment.size) ||
      attachment.size < 12 || attachment.size > MAX_INLINE_VIDEO_BYTES) return null;
  if (/\.mp4$/i.test(attachment.name)) return 'video/mp4';
  if (/\.webm$/i.test(attachment.name)) return 'video/webm';
  return null;
}

// Keep the extension and a few trailing characters visible when CSS clips
// the leading portion. Short names still render verbatim with no ellipsis.
export function videoNameParts(name) {
  const match = /^(.*?)(\.(?:mp4|webm))$/is.exec(name);
  if (!match) return [name, ''];
  const characters = Array.from(match[1]);
  const suffixLength = Math.min(3, Math.max(0, characters.length - 1));
  const split = characters.length - suffixLength;
  return [characters.slice(0,split).join(''), characters.slice(split).join('') + match[2]];
}

export async function videoBlob(attachment, blob) {
  const type = inlineVideoType(attachment);
  if (!type || !(blob instanceof Blob) || blob.size !== attachment.size ||
      !['application/octet-stream', type].includes(blob.type)) throw new Error('Unsupported video attachment');
  const bytes = new Uint8Array(await blob.slice(0,12).arrayBuffer());
  const signature = type === 'video/mp4'
    ? bytes[4]===102 && bytes[5]===116 && bytes[6]===121 && bytes[7]===112
    : bytes[0]===0x1a && bytes[1]===0x45 && bytes[2]===0xdf && bytes[3]===0xa3;
  if (!signature) throw new Error('Invalid video container');
  // No HTML/object/embed, URLs or MIME supplied by the uploader are trusted.
  return new Blob([blob], {type});
}
