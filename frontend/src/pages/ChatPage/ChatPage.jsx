import { useState, useEffect } from 'react';
import { refreshCustomEmojis } from '../../services/customEmojis';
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
  useEffect(() => { refreshCustomEmojis().catch(() => {}); }, []);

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
      {showContactPanel && currentChat && !currentChat.draft && (
        <ContactPanel key={currentChat.id}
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