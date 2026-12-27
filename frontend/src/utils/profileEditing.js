/** Compare the values the existing API actually stores (both are trimmed). */
export function profileValues(username,status) {
  return {username:(username||'').trim(),status:(status||'').trim()};
}

export function profileChanged(me,values) {
  if(!me?.id)return false;
  const previous=profileValues(me.username,me.status);
  return previous.username!==values.username||previous.status!==values.status;
}

/**
 * Serialize own-profile writes across panel unmount/navigation, but never let
 * a stale operation block or apply to a different authenticated session.
 * The identity reader synchronizes the real auth store before a write/result.
 */
export function createProfileMutationGate(readIdentity) {
  let active=null;
  const listeners=new Set();
  const same=(a,b)=>Boolean(a?.userId&&b?.userId&&a.userId===b.userId&&a.session===b.session);
  const notify=()=>listeners.forEach(listener=>listener());
  return {
    subscribe(listener){listeners.add(listener);return ()=>listeners.delete(listener);},
    busy(identity){return same(active?.identity,identity)?active.kind:null;},
    begin(kind,expected){
      const identity=readIdentity();
      if(!same(identity,expected)||same(active?.identity,identity))return null;
      const task={kind,identity};
      active=task;
      notify();
      return {
        isCurrent:()=>same(identity,readIdentity()),
        finish(){
          if(active!==task)return;
          active=null;
          notify();
        },
      };
    },
  };
}
