import { useEffect,useState } from 'react';
import { fetchRichCapability } from '../services/richMessages';
import useAppStore from '../store/useAppStore';

const requests=new Map();
export default function useRichCapability(){
  const session=useAppStore(s=>s.sessionVersion);
  const [snapshot,setSnapshot]=useState(null);
  useEffect(()=>{
    let active=true;
    const load=()=>{
      if(!requests.has(session)){
        const request=fetchRichCapability().finally(()=>requests.delete(session));
        requests.set(session,request);
      }
      requests.get(session).then(enabled=>{if(active)setSnapshot({session,enabled});});
    };
    load();window.addEventListener('focus',load);
    return()=>{active=false;window.removeEventListener('focus',load);};
  },[session]);
  return snapshot?.session===session&&snapshot.enabled===true;
}
