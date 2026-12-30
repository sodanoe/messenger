import { tr } from '../i18n';
import { checkUploadPolicy, isImageUpload, uploadMedia } from './api';
import { MAX_ALBUM_IMAGES, pendingMediaItems, packPendingMedia, isPendingImage } from '../utils/pendingMedia';

export async function uploadMediaBatch(input, previous, isCurrent, deps = {checkUploadPolicy,isImageUpload,uploadMedia}) {
  const files=Array.isArray(input) ? input : input ? [input] : [];
  if (!files.length) return previous;
  let staged=pendingMediaItems(previous);
  // Preserve the established single-file workflow; albums contain images only.
  if (!files.every(deps.isImageUpload) || staged.some(item=>!isPendingImage(item))) {
    if (files.length!==1 || staged.length>1) throw new Error(tr('Альбом может содержать только фотографии'));
    staged=[];
  }
  if (staged.length+files.length>MAX_ALBUM_IMAGES) throw new Error(tr('Можно прикрепить не более 10 фотографий'));
  const checkCurrent=()=>{if(!isCurrent())throw new Error(tr('Загрузка отменена'));};
  const policies=[];
  for(const file of files){checkCurrent();policies.push(await deps.checkUploadPolicy(file));}
  const result=[...staged];
  for(let i=0;i<files.length;i++){
    checkCurrent();
    const media=await deps.uploadMedia(files[i],policies[i],isCurrent);
    checkCurrent();
    if(media?.id==null)throw new Error(tr('Не удалось загрузить файл'));
    if(!result.some(item=>item.id===media.id))result.push({...media,image:deps.isImageUpload(files[i])});
  }
  return packPendingMedia(result);
}
