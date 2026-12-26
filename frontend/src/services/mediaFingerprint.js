// The hint is never evidence for accepting new bytes. The authenticated server
// may reuse an already validated, accessible upload; a miss uses multipart.
function imageMime(bytes) {
  const starts = (...signature) => signature.every((v, i) => bytes[i] === v);
  const ascii = (pos, value) => [...value].every((c, i) => bytes[pos+i] === c.charCodeAt(0));
  if (starts(255,216,255)) return 'image/jpeg';
  if (starts(137,80,78,71,13,10,26,10)) return 'image/png';
  if (ascii(0,'GIF87a') || ascii(0,'GIF89a')) return 'image/gif';
  // Mirror the server's canonical header classification.
  if (ascii(0,'RIFF') && [0,1,2,3,4,5,6,7,8].some(pos=>ascii(pos,'WEBP'))) return 'image/webp';
  if (ascii(4,'ftyp') && ['heic','heif','heix','mif1'].some(brand=>ascii(8,brand))) return 'image/heic';
  return null;
}

export async function mediaFingerprint(file, image) {
  // SubtleCrypto is unavailable on plain HTTP LAN installations. Hashing is
  // optional, not a requirement for sending a supported attachment.
  if (!globalThis.crypto?.subtle || typeof file?.arrayBuffer !== 'function'
      || !Number.isSafeInteger(file.size) || file.size < 1) return null;
  try {
    const raw = await file.arrayBuffer();
    if (raw.byteLength !== file.size) return null;
    const mime = image ? imageMime(new Uint8Array(raw,0,Math.min(raw.byteLength,1024))) : null;
    if (image && !mime) return null;
    const hash = new Uint8Array(await globalThis.crypto.subtle.digest('SHA-256',raw));
    return {
      kind: image ? 'image' : 'file',
      raw_sha256: Array.from(hash,v=>v.toString(16).padStart(2,'0')).join(''),
      raw_size: file.size,
      original_name: file.name || 'unknown',
      ...(image ? {image_mime: mime} : {}),
    };
  } catch {
    // Failed/unavailable local hashing does not block the ordinary upload.
    return null;
  }
}
