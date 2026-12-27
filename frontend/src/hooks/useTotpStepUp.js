import { useEffect, useState } from 'react';
import { totpStatus, factorReady, stepUpBody } from '../services/totp';
import useAppStore from '../store/useAppStore';

export default function useTotpStepUp(active=true) {
  const sessionVersion = useAppStore(s=>s.sessionVersion);
  const [snapshot,setSnapshot] = useState(null);
  const [method,setMethod] = useState('totp');
  const [code,setCode] = useState('');
  const [reload,setReload] = useState(0);
  const key=sessionVersion+':'+reload;
  const status=snapshot?.key===key?snapshot.status:null;
  useEffect(()=>{
    const refresh=()=>{setReload(v=>v+1);setCode('');setMethod('totp');};
    window.addEventListener('msng:totp-security-updated',refresh);
    return()=>window.removeEventListener('msng:totp-security-updated',refresh);
  },[]);
  useEffect(()=>{
    if (!active) return;
    const controller = new AbortController();
    totpStatus(controller.signal).then(result=>{
      if (!controller.signal.aborted) setSnapshot({key,status:Boolean(result.enabled)});
    }).catch(error=>{
      if (!controller.signal.aborted) setSnapshot({key,status:error.status===404 ? false : 'error'});
    });
    return ()=>{controller.abort();setCode('');setMethod('totp');};
  }, [active,key]);
  const clear=()=>setCode('');
  return {status, method, code, setMethod:value=>{setMethod(value);clear();},setCode,clear,
    reload:()=>{setSnapshot(null);setReload(v=>v+1);setMethod('totp');clear();},
    ready:status===false || (status===true && factorReady(method,code)),
    body:()=>stepUpBody(status===true,method,code)};
}
