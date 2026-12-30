import {useEffect,useRef,useState} from 'react';
import {createPortal} from 'react-dom';
import {tr} from '../../../i18n';
import {categoryOrder} from '../../../utils/chatCategories';
import styles from './CategoryDialog.module.css';

function Modal({title,onClose,children}){
  const dialog=useRef(null);
  useEffect(()=>{
    const node=dialog.current;
    const opener=document.activeElement;
    const rowId=opener?.closest('[data-chat-row]')?.dataset.chatRow;
    node.showModal();
    return ()=>{
      node.close();
      if(opener?.isConnected)opener.focus({preventScroll:true});
      else if(rowId&&/^\d+$/.test(rowId)){
        const target=document.querySelector('[data-chat-row="'+rowId+'"] button')||document.querySelector('[data-sidebar-list] [aria-expanded]');
        target?.focus({preventScroll:true});
      }
    };
  },[]);
  return createPortal(<dialog ref={dialog} className={styles.dialog} aria-label={title} onCancel={event=>{event.preventDefault();onClose();}}>
    <header className={styles.header}><h2>{title}</h2><button type="button" onClick={onClose} aria-label={tr('Закрыть')}>×</button></header>
    {children}
  </dialog>,document.body);
}

export function CategoryManager({state,onClose}){
  const [name,setName]=useState('');
  const [editing,setEditing]=useState(null);
  const [confirm,setConfirm]=useState(null);
  const cats=state.snapshot?.categories??[];
  async function submit(event){
    event.preventDefault();
    if(state.busy||!name.trim()||[...name.trim()].length>40)return;
    const success=await state.mutate(editing==null?{type:'create',name:name.trim()}:{type:'rename',id:editing,name:name.trim()});
    if(success){setName('');setEditing(null);}
  }
  async function remove(id){
    if(await state.mutate({type:'delete',id})){
      setConfirm(null);
      if(editing===id){setEditing(null);setName('');}
    }
  }
  return <Modal title={tr('Категории чатов')} onClose={onClose}>
    <p>{tr('Категории видны только вам. Удаление категории не удаляет чаты.')}</p>
    {!state.snapshot?<div role="status">{state.error?tr('Не удалось загрузить категории'):tr('Загрузка…')}
      {state.error&&<button type="button" onClick={state.reload}>{tr('Повторить')}</button>}</div>:<>
      <form className={styles.form} onSubmit={submit}>
        <label>{tr(editing==null?'Новая категория':'Название категории')}<input value={name} onChange={event=>setName(event.target.value)} maxLength={40} disabled={state.busy}/></label>
        <button type="submit" disabled={state.busy||!name.trim()||(editing==null&&cats.length>=30)}>{tr(editing==null?'Создать':'Сохранить')}</button>
        {editing!=null&&<button type="button" onClick={()=>{setEditing(null);setName('');}} disabled={state.busy}>{tr('Отмена')}</button>}
      </form>
      <ul className={styles.list}>{cats.map((category,index)=><li key={category.id}>
        <span className={styles.name}>{category.name}</span>
        <button type="button" title={tr('Выше')} aria-label={tr('Поднять категорию {}',category.name)} disabled={state.busy||index===0} onClick={()=>state.mutate({type:'order',ids:categoryOrder(cats,category.id,-1)})}>↑</button>
        <button type="button" title={tr('Ниже')} aria-label={tr('Опустить категорию {}',category.name)} disabled={state.busy||index===cats.length-1} onClick={()=>state.mutate({type:'order',ids:categoryOrder(cats,category.id,1)})}>↓</button>
        <button type="button" aria-label={tr('Переименовать категорию {}',category.name)} disabled={state.busy} onClick={()=>{setEditing(category.id);setName(category.name);setConfirm(null);}}>✎</button>
        <button type="button" aria-label={tr('Удалить категорию {}',category.name)} disabled={state.busy} onClick={()=>setConfirm(category.id)}>×</button>
        {confirm===category.id&&<div className={styles.confirm}>
          <span>{tr('Вернуть чаты в обычные разделы?')}</span>
          <button type="button" disabled={state.busy} onClick={()=>remove(category.id)}>{tr('Удалить')}</button>
          <button type="button" onClick={()=>setConfirm(null)}>{tr('Отмена')}</button>
        </div>}
      </li>)}</ul>
    </>}
    {state.error&&state.snapshot&&<p role="alert">{tr('Не удалось сохранить категории. Повторите действие.')}</p>}
  </Modal>;
}

export function MoveCategoryDialog({state,chat,onClose,assigned,onMove}){
  const cats=state.snapshot?.categories??[];
  return <Modal title={tr('Переместить в категорию')} onClose={onClose}>
    <p>{chat.name||tr('Чат')}</p>
    {(chat.favorite||chat.archived)&&<p>{tr('Избранное и архив остаются в своих разделах.')}</p>}
    <div className={styles.choices}>
      <button type="button" aria-pressed={assigned==null} disabled={state.busy} onClick={()=>onMove(null)}>{tr('Без категории')}</button>
      {cats.map(cat=><button type="button" key={cat.id} aria-pressed={assigned===cat.id} disabled={state.busy} onClick={()=>onMove(cat.id)}>{cat.name}</button>)}
    </div>
    {state.error&&<p role="alert">{tr('Не удалось сохранить категории. Повторите действие.')}</p>}
  </Modal>;
}
