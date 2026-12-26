import { inlineVideoType, MAX_INLINE_VIDEO_BYTES } from './inlineVideo.js';

export const MAX_POSTER_BYTES = 64 * 1024;
const MAX_EDGE = 320;

export function posterPath(attachment) {
  return inlineVideoType(attachment) ? '/media/poster/'+attachment.url.slice('/media/'.length) : null;
}

function encode(canvas,quality) {
  return new Promise(resolve=>{
    const timer=setTimeout(()=>resolve(null),500);
    canvas.toBlob(blob=>{clearTimeout(timer);resolve(blob);},'image/jpeg',quality);
  });
}

// Native browser decoding of the uploader's local file, not server FFmpeg.
// Never read network URLs; only a caller-owned Blob or an already loaded video.
export async function captureVideoFrame(video,limit=MAX_POSTER_BYTES) {
  if(!video || video.readyState<2 || !video.videoWidth || !video.videoHeight)return null;
  const maxBytes=Math.min(limit,MAX_POSTER_BYTES);
  if(!Number.isSafeInteger(maxBytes) || maxBytes<256)return null;
  const canvas=document.createElement('canvas');
  const ratio=Math.min(1,MAX_EDGE/Math.max(video.videoWidth,video.videoHeight));
  canvas.width=Math.max(1,Math.round(video.videoWidth*ratio));
  canvas.height=Math.max(1,Math.round(video.videoHeight*ratio));
  const context=canvas.getContext('2d',{alpha:false});
  if(!context)return null;
  try {
    context.drawImage(video,0,0,canvas.width,canvas.height);
    for(const quality of [.78,.55,.35]){
      const blob=await encode(canvas,quality);
      if(blob?.type==='image/jpeg' && blob.size && blob.size<=maxBytes)return blob;
    }
  } catch { /* Unsupported frame or browser encoder: retain ordinary player. */ }
  return null;
}

export async function captureLocalVideo(file,signal) {
  if(signal?.aborted || !file || !/\.(mp4|webm)$/i.test(file.name || '') || file.size>MAX_INLINE_VIDEO_BYTES || file.size<256)return null;
  if(typeof document==='undefined' || typeof URL.createObjectURL!=='function')return null;
  const video=document.createElement('video');
  video.muted=true;
  video.playsInline=true;
  video.preload='auto';
  const url=URL.createObjectURL(file);
  let onReady,onError,onAbort,timer;
  try {
    const loaded=await new Promise(resolve=>{
      onReady=()=>resolve(true);onError=()=>resolve(false);onAbort=()=>resolve(false);
      signal?.addEventListener('abort',onAbort,{once:true});
      video.addEventListener('loadeddata',onReady,{once:true});
      video.addEventListener('error',onError,{once:true});
      timer=setTimeout(()=>resolve(false),2200);
      video.src=url;
    });
    return loaded && !signal?.aborted ? await captureVideoFrame(video,file.size) : null;
  } catch { return null; }
  finally {
    clearTimeout(timer);
    signal?.removeEventListener('abort',onAbort);
    video.removeEventListener('loadeddata',onReady);
    video.removeEventListener('error',onError);
    video.pause();
    video.removeAttribute('src');
    video.load();
    URL.revokeObjectURL(url);
  }
}
