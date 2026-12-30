import * as richContent from '../utils/richContent';
import {mediaWire,requestMedia,sameMediaReference} from '../utils/pendingMedia';
import { api } from './api';
import { RICH_FORMAT,RICH_LIMITS,canonicalizeRich,canonicalStringify } from '../utils/richContent';
import { postWithRetry,requestId } from './sendMessage';

/** Explicit routes only. Never send rich through the older tolerant schema. */
export async function fetchRichCapability(signal) {
  try {
    const data=await api('/capabilities','GET',null,false,signal);
    return data?.rich_v1_write_enabled===true&&Array.isArray(data.message_content_formats)&&data.message_content_formats.includes(RICH_FORMAT)&&
      Object.entries(RICH_LIMITS).every(([key,value])=>data.rich_v1_limits?.[key]===value);
  }catch{return false;}
}
const sameDoc=(a,b)=>canonicalStringify(a)===canonicalStringify(b);
export function richMediaReferencesValid(doc,reference){
  try{
    const refs=Reflect.get(richContent,'richImageAttachmentIds')?.(doc) ?? new Set();
    const allowed=new Set(Array.isArray(reference)?reference:reference==null?[]:[reference]);
    return [...refs].every(id=>allowed.has(id));
  }catch{return false;}
}
export function newRichRequest(input,mediaId=null,replyId=null,prior=null,threadRootId=null){
  const {doc,content}=canonicalizeRich(input);
  if(!content.trim()&&!mediaId)throw new TypeError('Empty rich-v1 message');
  if(!richMediaReferencesValid(doc,mediaId))throw new TypeError('Missing rich image attachment');
  if(prior?.content_format===RICH_FORMAT&&sameDoc(prior.rich_content,doc)&&sameMediaReference(requestMedia(prior),mediaId)&&
    prior.reply_to_id===replyId&&(prior.thread_root_id??null)===threadRootId)return prior;
  // Projection kept locally for previews/failed send, never transmitted.
  return {content_format:RICH_FORMAT,rich_content:doc,content,...mediaWire(mediaId),reply_to_id:replyId,
    client_id:requestId(),...(threadRootId==null?{}:{thread_root_id:threadRootId})};
}
function wire(request){
  if(request.content_format!==RICH_FORMAT)throw new TypeError('Invalid rich-v1 request');
  const {doc,content}=canonicalizeRich(request.rich_content);
  if(!content.trim()&&!requestMedia(request))throw new TypeError('Empty rich-v1 message');
  if(!richMediaReferencesValid(doc,requestMedia(request)))throw new TypeError('Missing rich image attachment');
  return {content_format:RICH_FORMAT,rich_content:doc,client_id:request.client_id,...mediaWire(requestMedia(request))};
}
export function postRichMessage(chatId,request){
  return postWithRetry('/chats/'+chatId+'/messages/rich',{...wire(request),reply_to_id:request.reply_to_id??null,
    ...(request.thread_root_id==null?{}:{thread_root_id:request.thread_root_id})});
}
export function postRichDirectMessage(userId,request){
  if(request.reply_to_id!=null||request.thread_root_id!=null)throw new TypeError('Invalid direct first-send reply');
  return postWithRetry('/chats/direct/messages/rich',{...wire(request),user_id:userId});
}
export function editRichMessage(chatId,messageId,input,expectedRevision){
  const {doc,content}=canonicalizeRich(input);
  if(!content.trim()||typeof expectedRevision!=='string'||!/^[0-9a-f]{64}$/.test(expectedRevision))throw new TypeError('Invalid rich-v1 edit');
  return api('/chats/'+chatId+'/messages/'+messageId+'/rich','PUT',{
    content_format:RICH_FORMAT,rich_content:doc,expected_content_revision:expectedRevision,
  },false);
}

export function richWriteError(error){
  if(error?.status===422||error?.status===413)return 'Форматированный текст не принят сервером. Черновик сохранён.';
  if(error?.message==='Rich message writes are disabled'||[403,404,405].includes(error?.status))return 'Отправка форматированных сообщений пока недоступна на сервере.';
  if(error?.status===409)return 'Сообщение уже изменилось. Отмените и откройте его заново.';
  return null;
}
