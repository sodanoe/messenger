import { useCallback, useEffect } from 'react';

const PRELOAD_MARGIN=160;

// Called on native scroll independently of whether that scroll changed the
// virtual anchor. The observer also fills a first page that fits the viewport
// (no possible scroll event), or a viewport enlarged by rotation/resize.
export function useAutoHistoryEdge({boxRef,edgeRef,enabled,onLoad,canLoad}) {
  const probe=useCallback(()=>{
    if(!enabled)return;
    const box=boxRef.current,edge=edgeRef.current;
    if(!box||!edge||!box.clientHeight||!edge.isConnected)return;
    const viewport=box.getBoundingClientRect(),rect=edge.getBoundingClientRect();
    if(rect.bottom<viewport.top-PRELOAD_MARGIN||rect.top>viewport.bottom+PRELOAD_MARGIN)return;
    if(canLoad&&!canLoad(box,edge))return;
    onLoad();
  },[boxRef,edgeRef,enabled,onLoad,canLoad]);
  useEffect(()=>{
    if(!enabled)return;
    const box=boxRef.current,edge=edgeRef.current;
    if(!box||!edge)return;
    const frame=requestAnimationFrame(probe);
    const observer=typeof IntersectionObserver!=='undefined'?new IntersectionObserver(probe,{
      root:box,rootMargin:PRELOAD_MARGIN+'px 0px',
    }):null;
    observer?.observe(edge);
    const resize=new ResizeObserver(probe);
    resize.observe(box);
    return ()=>{
      cancelAnimationFrame(frame);
      observer?.disconnect();
      resize.disconnect();
    };
  },[boxRef,edgeRef,enabled,probe]);
  return probe;
}
