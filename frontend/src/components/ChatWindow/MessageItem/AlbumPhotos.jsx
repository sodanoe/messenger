import {usePrivateImage} from '../../../hooks/usePrivateImage';
import * as richContent from '../../../utils/richContent';
import DecodedMessagePhoto from '../../DecodedMessagePhoto';
import {tr} from '../../../i18n';
import styles from './AlbumPhotos.module.css';

function Photo({item,onOpen,lazy,photoProps}) {
  const src=usePrivateImage(item.url);
  return <DecodedMessagePhoto src={src} alt={item.original_name||tr('Фото')}
    className={styles.photo} placeholderClassName={styles.placeholder} onOpen={onOpen} lazy={lazy} {...photoProps}/>;
}

export default function AlbumPhotos({message,onOpen,lazy=false,singlePhotoProps}) {
  if(message.attachment)return null;
  const referenced=Reflect.get(richContent,"richReferencedAttachmentIds")?.(message)||new Set();
  const items=Array.isArray(message.attachments)&&message.attachments.length
    ?message.attachments.filter(item=>item?.url?.startsWith('/media/')&&!item.url.endsWith('.bin')&&!referenced.has(item.id))
    :message.media_url?[{id:'legacy',url:message.media_url}]:[];
  if(!items.length)return null;
  if(items.length===1)return <Photo item={items[0]} onOpen={onOpen} lazy={lazy} photoProps={singlePhotoProps}/>;
  return <div className={styles.album}>{items.map(item=><Photo key={item.id} item={item} onOpen={onOpen} lazy={lazy} {...photoProps}/>)}</div>;
}
