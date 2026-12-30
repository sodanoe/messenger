import {api} from './api';
import {validateCategories} from '../utils/chatCategories';

export async function fetchChatCategories(signal){
  return validateCategories(await api('/chat-categories/','GET',null,true,signal));
}
export async function mutateChatCategories(operation,revision,signal){
  let path='/chat-categories/', method, body={expected_revision:revision};
  switch(operation.type){
    case 'create':method='POST';body.name=operation.name;break;
    case 'rename':method='PATCH';path+=operation.id;body.name=operation.name;break;
    case 'delete':method='DELETE';path+=operation.id;break;
    case 'order':method='PUT';path+='order';body.category_ids=operation.ids;break;
    case 'assign':method='PUT';path+='assignments/'+operation.chatId;body.category_id=operation.categoryId??null;break;
    default:throw new TypeError('Unknown category operation');
  }
  return validateCategories(await api(path,method,body,true,signal));
}
