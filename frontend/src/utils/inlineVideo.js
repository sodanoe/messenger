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

// Keep meaningful filenames as written, even when long. Only hide display
// noise from a recognizably opaque, long ASCII identifier; the actual filename
// remains the download name and accessible title/label.
export function isTechnicalVideoName(name) {
  const match=/^([A-Za-z0-9_-]+)\.(?:mp4|webm)$/i.exec(name);
  if(!match||match[1].length<48)return false;
  const stem=match[1];
  if(/^[a-f0-9]{48,}$/i.test(stem))return true;
  return stem.split(/[_-]/).some(part=>part.length>=32&&/[A-Za-z]/.test(part)&&/\d/.test(part)&&
    (/[A-Z]/.test(part)&&/[a-z]/.test(part)||part.length>=48))||
    (stem.length>=64&&/[A-Z]{2,}/.test(stem)&&/[a-z]/.test(stem)&&stem.split(/[_-]/).some(part=>part.length>=48));
}

export function videoDimensions(width,height) {
  return Number.isSafeInteger(width)&&Number.isSafeInteger(height)&&width>0&&height>0?{width,height}:null;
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

// The compositor callback is stronger than loadedmetadata/loadeddata: it
// reports a submitted native frame. Older engines can only expose decoded
// data; allow a paint opportunity before revealing their video surface.
export function observeVideoFrame(video,onFrame) {
  let stopped=false,frameCallback=null,firstPaint=null,secondPaint=null;
  const events=['loadeddata','canplay','playing','timeupdate'];
  function stop(){
    if(stopped)return;
    stopped=true;
    if(frameCallback!==null){
      try { video.cancelVideoFrameCallback?.(frameCallback); } catch { /* The lease still becomes inert. */ }
    }
    if(firstPaint!==null)cancelAnimationFrame(firstPaint);
    if(secondPaint!==null)cancelAnimationFrame(secondPaint);
    for(const type of events)video.removeEventListener(type,decoded);
  }
  function finish(){
    if(stopped)return;
    stop();
    onFrame();
  }
  function decoded(){
    if(stopped||firstPaint!==null||secondPaint!==null||video.readyState<2||
       !videoDimensions(video.videoWidth,video.videoHeight))return;
    firstPaint=requestAnimationFrame(()=>{
      firstPaint=null;
      secondPaint=requestAnimationFrame(()=>{
        secondPaint=null;
        if(video.readyState>=2&&videoDimensions(video.videoWidth,video.videoHeight))finish();
      });
    });
  }
  if(typeof video.requestVideoFrameCallback==='function'){
    try {
      frameCallback=video.requestVideoFrameCallback(()=>{
        frameCallback=null;
        finish();
      });
      return stop;
    } catch { /* Older/incomplete implementations can use decoded-data events. */ }
  }
  for(const type of events)video.addEventListener(type,decoded);
  decoded();
  return stop;
}
