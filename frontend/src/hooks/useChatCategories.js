import {useEffect,useRef,useState,useCallback} from 'react';
import {fetchChatCategories,mutateChatCategories} from '../services/chatCategories';
import toast from 'react-hot-toast';
import {tr} from '../i18n';
import useAppStore from '../store/useAppStore';

const EMPTY={snapshot:null,busy:false,error:null};
export function useChatCategories(account,session){
  const [view,setView]=useState(EMPTY);
  const scope=useRef(null);
  const current=useCallback(ref=>scope.current===ref&&useAppStore.getState().sessionVersion===ref.session&&useAppStore.getState().me?.id===ref.account,[]);
  const reload=useCallback(async()=>{
    const ref=scope.current;
    if(!ref||!current(ref))return;
    if(ref.mutation||ref.load){ref.dirty=true;return;}
    ref.load=new AbortController();
    try{
      const data=await fetchChatCategories(ref.load.signal);
      if(current(ref)&&!ref.mutation&&!ref.load.signal.aborted){ref.snapshot=data;setView({snapshot:data,busy:false,error:null});}
    } catch(error){
      if(current(ref)&&!ref.load.signal.aborted)setView(previous=>({...previous,error}));
    } finally{
      ref.load=null;
      if(current(ref)&&ref.dirty&&!ref.mutation){ref.dirty=false;void reload();}
    }
  },[current]);
  useEffect(()=>{
    if(!account)return;
    const ref={account,session,snapshot:null,load:null,mutation:null,dirty:false};
    scope.current=ref;
    // The parent keys the component per verified session/account; do not
    // persist private category state on the device.
    void reload();
    const refresh=()=>{if(!document.hidden)void reload();};
    window.addEventListener('focus',refresh);
    window.addEventListener('online',refresh);
    window.addEventListener('msng:chat-categories-updated',refresh);
    document.addEventListener('visibilitychange',refresh);
    return ()=>{
      scope.current=null;
      ref.load?.abort();ref.mutation?.abort();
      window.removeEventListener('focus',refresh);
      window.removeEventListener('online',refresh);
      window.removeEventListener('msng:chat-categories-updated',refresh);
      document.removeEventListener('visibilitychange',refresh);
    };
  },[account,session,reload]);
  async function mutate(operation){
    const ref=scope.current;
    if(!ref||!current(ref)||!ref.snapshot||ref.mutation)return false;
    ref.mutation=new AbortController();
    // Invalidate any read started before this mutation; never regress to an
    // older snapshot. A realtime hint is coalesced until the write settles.
    ref.load?.abort();
    setView(previous=>({...previous,busy:true,error:null}));
    try{
      const data=await mutateChatCategories(operation,ref.snapshot.revision,ref.mutation.signal);
      if(!current(ref))return false;
      ref.snapshot=data;setView({snapshot:data,busy:false,error:null});return true;
    } catch(error){
      if(current(ref)){setView(previous=>({...previous,busy:false,error}));ref.dirty=true;toast.error(error.status===409?tr("Категории изменились. Повторите действие."):tr("Не удалось сохранить категории. Повторите действие."));}
      return false;
    } finally{
      ref.mutation=null;
      if(current(ref)&&ref.dirty){ref.dirty=false;void reload();}
    }
  }
  return {...view,reload,mutate};
}
