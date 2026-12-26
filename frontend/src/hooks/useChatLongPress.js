import { useEffect, useRef } from 'react';

// Touch long press must not open the conversation or intercept a normal
// scroll. Keyboard users retain the separate focusable actions button.
export function useChatLongPress(onActions,onSelect) {
  const gesture=useRef(null);
  const suppress=useRef(false);
  function cancel() {
    if (gesture.current) clearTimeout(gesture.current.timer);
    gesture.current=null;
  }
  useEffect(()=>()=>{if(gesture.current) clearTimeout(gesture.current.timer);},[]);
  return {
    onPointerDown:event=>{
      cancel();suppress.current=false;
      if (event.pointerType!=='touch'||!event.isPrimary) return;
      const opener=event.currentTarget;
      const info={x:event.clientX,y:event.clientY,id:event.pointerId,timer:null};
      info.timer=setTimeout(()=>{
        if(gesture.current!==info||!opener.isConnected) return;
        suppress.current=true;
        gesture.current=null;
        onActions({currentTarget:opener,fromLongPress:true});
      },550);
      gesture.current=info;
    },
    onPointerMove:event=>{
      const g=gesture.current;
      if(g&&g.id===event.pointerId&&Math.hypot(event.clientX-g.x,event.clientY-g.y)>8) cancel();
    },
    onPointerUp:cancel,onPointerCancel:cancel,onPointerLeave:cancel,
    onContextMenu:event=>{
      // Browsers may generate a native context menu around the same touch
      // gesture. Open once, suppress the following synthetic click.
      if(event.nativeEvent.pointerType==='touch'||suppress.current||gesture.current) {
        event.preventDefault();
        if(suppress.current) return;
        cancel();suppress.current=true;onActions({currentTarget:event.currentTarget,fromLongPress:true});
      }
    },
    onClick:event=>{
      if(suppress.current&&event.detail!==0){suppress.current=false;event.preventDefault();event.stopPropagation();return;}
      if(suppress.current&&event.nativeEvent.pointerType==='touch'){suppress.current=false;event.preventDefault();return;}
      suppress.current=false;onSelect();
    },
  };
}
