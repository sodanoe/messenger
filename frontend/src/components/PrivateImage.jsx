import { usePrivateImage } from '../hooks/usePrivateImage';

export default function PrivateImage({ path, children = null, alt = '', ...props }) {
  const src = usePrivateImage(path);
  return src ? <img src={src} alt={alt} {...props} /> : children;
}

export function Avatar({ path, children }) {
  return (
    <PrivateImage path={path} alt="Аватар"
      style={{ width: '100%', height: '100%', borderRadius: '50%', objectFit: 'cover' }}>
      {children}
    </PrivateImage>
  );
}
