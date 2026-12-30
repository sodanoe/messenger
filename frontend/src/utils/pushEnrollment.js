/** Web Push enrollment only follows an explicit settings click. */
export function pushSupported(env=globalThis){
  return env.isSecureContext===true && typeof env.Notification==='function' &&
    typeof env.PushManager==='function' && Boolean(env.navigator?.serviceWorker?.register);
}
export function pushCanEnroll(status,env=globalThis){
  return pushSupported(env)&&status?.enrollment_enabled===true&&status?.delivery_available===true&&
    typeof status.application_server_key==='string'&&/^[A-Za-z0-9_-]{87}$/.test(status.application_server_key);
}
export function applicationKey(value,env=globalThis){
  return Uint8Array.from(env.atob(value.replace(/-/g,'+').replace(/_/g,'/')+'='),letter=>letter.charCodeAt(0));
}
// Dependencies injected for deterministic offline tests. No automatic
// subscription or permission prompts on mount, login, refresh or status GET.
export async function enrollPush({status,env=globalThis,isCurrent,save}){
  if(!pushCanEnroll(status,env)||!isCurrent())return null;
  let permission=env.Notification.permission;
  if(permission==='default')permission=await env.Notification.requestPermission();
  if(permission!=='granted'||!isCurrent())return null;
  await env.navigator.serviceWorker.register('/sw.js',{updateViaCache:'none'});
  const registration=await env.navigator.serviceWorker.ready;
  if(!isCurrent())return null;
  let subscription=await registration.pushManager.getSubscription();
  let created=false;
  try{
    if(!subscription){
      subscription=await registration.pushManager.subscribe({userVisibleOnly:true,applicationServerKey:applicationKey(status.application_server_key,env)});
      created=true;
    }
    if(!isCurrent())return null;
    const record=await save(subscription.toJSON());
    if(!isCurrent())return null;
    created=false;
    return record;
  }finally{
    // Do not touch an existing browser subscription possibly owned by a
    // different login. Roll back only a new local subscription we created.
    if(created)await subscription?.unsubscribe().catch(()=>{});
  }
}
