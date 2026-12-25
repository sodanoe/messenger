import { senderDisplayName } from '../../utils/chatPresentation';
import useAppStore from '../../store/useAppStore';
import { Avatar } from '../PrivateImage';
import { initials } from '../../utils/format';
import { getAvatarColor } from '../../utils/avatarColor';

export default function MessageSenderAvatar({ message, avatars, className }) {
  const me = useAppStore(s => s.me);
  const chat = useAppStore(s => s.currentChat);
  const name = senderDisplayName(message, me, chat);
  const path = message.sender_id === me?.id ? me?.avatar_url :
    chat?.type === 'direct' ? chat.avatar_url : avatars?.get(message.sender_id);
  return <span aria-hidden="true" className={className} style={{ background: getAvatarColor(name) }}>
    <Avatar path={path}>{initials(name)}</Avatar>
  </span>;
}
