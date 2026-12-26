import { useCallback, useEffect, useState } from 'react';
import { api } from '../services/api';
import useAppStore from '../store/useAppStore';
import { createPrivateImageCache } from '../services/privateImageCache';
import { MAX_POSTER_BYTES, posterPath } from '../utils/videoPoster';

const cache=createPrivateImageCache({
  load:async(path,signal)=>{
    const blob=await api(path,'GET',null,true,signal);
    if(blob?.type!=='image/jpeg' || !blob.size || blob.size>MAX_POSTER_BYTES)throw new Error('Invalid video poster');
    return blob;
  },
  maxIdleEntries:40,maxIdleBytes:2*1024*1024,idleMs:60_000,
});
useAppStore.subscribe((state,previous)=>{
  if(state.sessionVersion!==previous.sessionVersion || (!state.token && previous.token))cache.clear();
});

export function useVideoPoster(attachment,ref) {
  const [visible,setVisible]=useState(false);
  const [result,setResult]=useState(null);
  const [revision,setRevision]=useState(0);
  const session=useAppStore(state=>state.sessionVersion);
  const tokenAvailable=useAppStore(state=>Boolean(state.token));
  const path=posterPath(attachment);
  const scope=`${session}:${path}`;
  useEffect(()=>{
    const node=ref.current;
    if(!node || !path || visible)return;
    const observer=new IntersectionObserver(entries=>{
      if(entries.some(entry=>entry.isIntersecting)){
        setVisible(true);observer.disconnect();
      }
    },{rootMargin:'100px'});
    observer.observe(node);
    return ()=>observer.disconnect();
  },[visible,path,ref]);
  useEffect(()=>{
    if(!path || !visible || !tokenAvailable)return;
    const lease=cache.acquire(path,session);
    let active=true;
    lease.promise.then(url=>{
      if(active)setResult({scope,status:'ready',url});
    }).catch(error=>{
      if(active)setResult({scope,status:error?.status===404?'missing':'error'});
    });
    return ()=>{active=false;lease.release();};
  },[path,scope,session,visible,tokenAvailable,revision]);
  const current=result?.scope===scope?result:null;
  const reload=useCallback(()=>setRevision(value=>value+1),[]);
  return {status:current?.status,url:current?.status==='ready' && tokenAvailable ? current.url : null,reload};
}
