import { useState, useEffect } from 'react';
import { api } from '../../services/api';
import { useWebSocket } from '../../hooks/useWebSocket';
import Sidebar from '../../components/Sidebar/Sidebar';
import ChatWindow from '../../components/ChatWindow/ChatWindow';
import ContactPanel from '../../components/RightPanel/ContactPanel/ContactPanel';
import useAppStore from '../../store/useAppStore';
import styles from './ChatPage.module.css';

export default function ChatPage() {
  useWebSocket();

  const currentChat = useAppStore((s) => s.currentChat);
  const version = useAppStore(s => s.chatVersion);
  const setCustomEmojis = useAppStore(s => s.setCustomEmojis);
  useEffect(() => {
    api('/emojis/').then(data => setCustomEmojis(data.emojis || [])).catch(() => {});
  }, [setCustomEmojis]);

  return (
    <div className={`${styles.app} ${currentChat ? styles.chatOpen : ''}`}>
      <Sidebar />
      <Conversation key={version} currentChat={currentChat} />
    </div>
  );
}

function Conversation({ currentChat }) {
  const [showContactPanel, setShowContactPanel] = useState(false);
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
      {showContactPanel && currentChat && (
        <ContactPanel key={currentChat.id}
          onMembers={() => {
            setShowContactPanel(false);
            setShowGroupInfo(true);
          }}
          onClose={() => setShowContactPanel(false)}
          onOpenSearch={() => {
            setShowContactPanel(false);
            setSearchOpen(true);
          }}
        />
      )}
    </>
  );
}