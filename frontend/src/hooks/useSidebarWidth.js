import {useEffect,useRef,useState} from 'react';
import {readSidebarWidth,writeSidebarWidth,sidebarWidthBounds,normalizeSidebarWidth,SIDEBAR_DEFAULT} from '../utils/sidebarPreferences';

export function useSidebarWidth(workspace,account,session,rightOpen){
  const key=session+':'+(account??'guest');
  const [stored,setStored]=useState(null);
  const desired=stored?.key===key?stored.value:readSidebarWidth(account);
  const [geometry,setGeometry]=useState(()=>({width:window.innerWidth,desktop:window.innerWidth>=768}));
  const gesture=useRef(null);
  const [drag,setDrag]=useState(null);
  useEffect(()=>{
    const node=workspace.current;
    if(!node)return;
    const measure=()=>{
      const style=getComputedStyle(node);
      const width=node.clientWidth-(parseFloat(style.paddingLeft)||0)-(parseFloat(style.paddingRight)||0);
      setGeometry(previous=>previous.width===width&&previous.desktop===(window.innerWidth>=768)?previous:{width,desktop:window.innerWidth>=768});
    };
    measure();
    const observer=new ResizeObserver(measure);observer.observe(node);
    window.addEventListener('resize',measure);
    return ()=>{observer.disconnect();window.removeEventListener('resize',measure);};
  },[workspace]);
  const {min,max}=sidebarWidthBounds(geometry.width,geometry.desktop&&rightOpen?320:0);
  const width=Math.max(min,Math.min(max,drag?.key===key?drag.width:desired));
  const enabled=geometry.desktop&&max>min&&account!=null;
  function commit(value){
    const normalized=normalizeSidebarWidth(value);
    setStored({key,value:normalized});writeSidebarWidth(account,normalized);
  }
  function stop(event,save){
    const active=gesture.current;
    if(!active||active.pointerId!==event.pointerId)return;
    gesture.current=null;
    setDrag(null);
    if(save&&active.key===key&&enabled&&active.moved)commit(Math.max(min,Math.min(max,active.width)));
  }
  return {width,min,max,enabled,props:{
    onPointerDown:event=>{
      if(!enabled||event.button!==0||event.pointerType==='touch')return;
      event.preventDefault();
      event.currentTarget.focus({preventScroll:true});
      event.currentTarget.setPointerCapture(event.pointerId);
      gesture.current={key,pointerId:event.pointerId,startX:event.clientX,startWidth:width,width,moved:false};
    },
    onPointerMove:event=>{
      const active=gesture.current;
      if(!active||active.key!==key||active.pointerId!==event.pointerId||!enabled)return;
      const next=Math.max(min,Math.min(max,Math.round(active.startWidth+event.clientX-active.startX)));
      if(next!==active.startWidth)active.moved=true;
      active.width=next;setDrag({key,width:next});
    },
    onPointerUp:event=>stop(event,true),
    onPointerCancel:event=>stop(event,false),
    onLostPointerCapture:event=>stop(event,false),
    onDoubleClick:()=>{if(enabled)commit(SIDEBAR_DEFAULT);},
    onKeyDown:event=>{
      if(event.key==='Escape'&&gesture.current){gesture.current=null;setDrag(null);event.preventDefault();return;}
      const next={ArrowLeft:width-8,ArrowRight:width+8,Home:min,End:max,Enter:SIDEBAR_DEFAULT}[event.key];
      if(next==null||!enabled)return;
      event.preventDefault();
      commit(event.key==='Enter'?next:Math.max(min,Math.min(max,next)));
    },
  }};
}
