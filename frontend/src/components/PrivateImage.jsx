import { useEffect, useRef, useState } from 'react';
import { tr } from '../i18n';
import { usePrivateImage } from '../hooks/usePrivateImage';

export default function PrivateImage({ path, children = null, alt = '', lazy = false, ...props }) {
  const box = useRef(null);
  const [visible, setVisible] = useState(false);
  const supportsObserver = typeof IntersectionObserver !== 'undefined';
  useEffect(() => {
    if (!lazy || !box.current || !supportsObserver) return;
    const node = box.current;
    const observer = new IntersectionObserver(([entry]) => setVisible(entry.isIntersecting), {
      root: node.closest('[data-media-panel]'), rootMargin: '120px',
    });
    observer.observe(node);
    return () => observer.disconnect();
  }, [lazy, path, supportsObserver]);
  const src = usePrivateImage(!lazy || !supportsObserver || visible ? path : null);
  const image = src ? <img src={src} alt={alt} {...props} /> : children;
  // Browser loading="lazy" cannot defer the authorized Blob download in the
  // hook. Gate that request on intersection too and release off-screen refs.
  return lazy ? <span ref={box} style={{display:'block',width:'100%',height:'100%'}}>{image}</span> : image;
}

export function Avatar({ path, children }) {
  return (
    <PrivateImage path={path} alt={tr("Аватар")}
      style={{ width: '100%', height: '100%', borderRadius: '50%', objectFit: 'cover' }}>
      {children}
    </PrivateImage>
  );
}
