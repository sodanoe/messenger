import { useState, useEffect, useRef, useCallback } from 'react';
import { refreshCustomEmojis } from '../../services/customEmojis';
import { useWebSocket } from '../../hooks/useWebSocket';
import {useSidebarWidth} from '../../hooks/useSidebarWidth';
import {tr} from '../../i18n';
import Sidebar from '../../components/Sidebar/Sidebar';
import AdminWorkspace from '../../components/Sidebar/AdminWorkspace';
import ChatWindow from '../../components/ChatWindow/ChatWindow';
import ContactPanel from '../../components/RightPanel/ContactPanel/ContactPanel';
import useAppStore from '../../store/useAppStore';
import styles from './ChatPage.module.css';

export default function ChatPage() {
  useWebSocket();

  const workspace=useRef(null);
  const account=useAppStore(s=>s.me?.id);
  const session=useAppStore(s=>s.sessionVersion);
  const [rightPanelVersion,setRightPanelVersion]=useState(null);
  const currentChat = useAppStore((s) => s.currentChat);
  const version = useAppStore(s => s.chatVersion);
  const width=useSidebarWidth(workspace,account,session,rightPanelVersion===version);
  const onRightPanel=useCallback(open=>setRightPanelVersion(open?version:null),[version]);
  const showAdmin = useAppStore(s => s.adminWorkspaceOpen && s.isAdmin);
  const adminOpener = useRef(null);
  const closeAdmin = useCallback(() => useAppStore.getState().setAdminWorkspaceOpen(false), []);

  function openAdmin() {
    if (!useAppStore.getState().isAdmin) return;
    adminOpener.current = document.activeElement;
    useAppStore.getState().setAdminWorkspaceOpen(true);
  }

  useEffect(() => {
    if (showAdmin || !adminOpener.current) return;
    const opener = adminOpener.current;
    adminOpener.current = null;
    const target = opener.isConnected ? opener : document.querySelector('[data-profile-menu]');
    target?.focus({preventScroll:true});
  }, [showAdmin]);
  useEffect(() => { refreshCustomEmojis().catch(() => {}); }, []);

  return (
    <>
      <div ref={workspace} style={{"--sidebar-width":width.width+"px"}} className={`${styles.app} ${currentChat ? styles.chatOpen : ''} ${showAdmin ? styles.adminOpen : ''}`}
        inert={showAdmin || undefined} aria-hidden={showAdmin || undefined}>
        <Sidebar onOpenAdmin={openAdmin} onNavigateChat={closeAdmin} />
        {width.enabled&&<div role="region" aria-label={tr("Ширина списка чатов")} className={styles.sidebarSplitterRegion}>
          <div role="separator" aria-orientation="vertical" aria-label={tr("Ширина списка чатов")} aria-valuemin={width.min} aria-valuemax={width.max} aria-valuenow={width.width} tabIndex={0} className={styles.sidebarSplitter} {...width.props}/>
        </div>}
        <Conversation key={version} currentChat={currentChat} onRightPanel={onRightPanel} />
      </div>
      {showAdmin && <AdminWorkspace onClose={closeAdmin} />}
    </>
  );
}

function Conversation({ currentChat,onRightPanel }) {
  const [contactPanel, setContactPanel] = useState(null);
  const showContactPanel = contactPanel !== null;
  const setShowContactPanel = useCallback((open, focusOnOpen = false) => {
    setContactPanel(open ? {focusOnOpen} : null);
    onRightPanel(open);
  }, [onRightPanel]);
  const [showGroupInfo, setShowGroupInfo] = useState(false);
  const [searchOpen, setSearchOpen] = useState(false);

  return (
    <>
      <ChatWindow
        showGroupInfo={showGroupInfo}
        setShowGroupInfo={setShowGroupInfo}
        showContactPanel={showContactPanel}
        setShowContactPanel={setShowContactPanel}
        searchOpen={searchOpen}
        setSearchOpen={setSearchOpen}
      />
      {showContactPanel && currentChat && !currentChat.draft && (
        <ContactPanel key={currentChat.id} focusOnOpen={contactPanel.focusOnOpen}
          onMembers={() => {
            setShowContactPanel(false);
            setShowGroupInfo(true);
          }}
          onClose={() => setShowContactPanel(false)}
        />
      )}
    </>
  );
}