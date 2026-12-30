import {usePrivateImage} from '../../../hooks/usePrivateImage';
import * as richContent from '../../../utils/richContent';
import DecodedMessagePhoto from '../../DecodedMessagePhoto';
import {tr} from '../../../i18n';
import styles from './AlbumPhotos.module.css';

function Photo({item,onOpen,lazy}) {
  const src=usePrivateImage(item.url);
  return <DecodedMessagePhoto src={src} alt={item.original_name||tr('Фото')}
    className={styles.photo} placeholderClassName={styles.placeholder} onOpen={onOpen} lazy={lazy}/>;
}

export default function AlbumPhotos({message,onOpen,lazy=false}) {
  if(message.attachment)return null;
  const referenced=Reflect.get(richContent,"richReferencedAttachmentIds")?.(message)||new Set();
  const items=Array.isArray(message.attachments)&&message.attachments.length
    ?message.attachments.filter(item=>item?.url?.startsWith('/media/')&&!item.url.endsWith('.bin')&&!referenced.has(item.id))
    :message.media_url?[{id:'legacy',url:message.media_url}]:[];
  if(!items.length)return null;
  return <div className={ items.length>1?styles.album:styles.single }>{items.map(item=><Photo key={item.id} item={item} onOpen={onOpen} lazy={lazy}/>)}</div>;
}
