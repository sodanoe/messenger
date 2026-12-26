import { useCallback, useEffect, useRef, useState } from 'react';
import brand from '../branding.json';
import { notificationOptions, openNotificationTarget } from '../utils/notificationTarget';

const PAGE_TITLE = brand.name;
let _audioCtx = null;
let swReg = null;
let registration = null;

function browserPermission() {
  return typeof window.Notification === 'function' ? Notification.permission : 'unsupported';
}

function ensureServiceWorker() {
  if (!navigator.serviceWorker?.register) return;
  if (!registration) {
    registration = navigator.serviceWorker.register('/sw.js',{updateViaCache:'none'})
      .then(reg => { swReg = reg; return reg; })
      .catch(() => { registration = null; return null; });
  }
  return registration;
}

function getAudioCtx() {
  if (!_audioCtx || _audioCtx.state === 'closed')
    _audioCtx = new (window.AudioContext || window.webkitAudioContext)();
  return _audioCtx;
}

function playNotifSound() {
  try {
    const ctx = getAudioCtx();
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.connect(gain);
    gain.connect(ctx.destination);
    osc.type = 'sine';
    osc.frequency.setValueAtTime(880, ctx.currentTime);
    osc.frequency.exponentialRampToValueAtTime(660, ctx.currentTime + 0.12);
    gain.gain.setValueAtTime(0.12, ctx.currentTime);
    gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + 0.35);
    osc.start(ctx.currentTime);
    osc.stop(ctx.currentTime + 0.35);
  } catch {
    // intentional
  }
}

async function showBrowserNotif(title,body,target) {
  const options = {...notificationOptions(body,target), icon:brand.icon_192};
  if (swReg) {
    try { await swReg.showNotification(title,options); return; }
    catch { /* desktop browsers can still show a regular notification */ }
  }
  try {
    const notice = new Notification(title,options);
    notice.onclick = () => {
      window.focus();
      openNotificationTarget(options.data);
      notice.close();
    };
  } catch { /* unavailable or OS permission changed */ }
}

export function useNotificationPermission() {
  const [permission,setPermission] = useState(browserPermission);

  async function requestPermission() {
    try {
      // Ask before awaiting worker registration, preserving activation from a
      // user's click in settings. The permission is browser/device-specific.
      const current = browserPermission();
      const next = current === 'default' ? await Notification.requestPermission() : current;
      setPermission(next);
      ensureServiceWorker();
      return next;
    } catch { return browserPermission(); }
  }

  useEffect(() => {
    ensureServiceWorker();
    const refresh = () => setPermission(browserPermission());
    window.addEventListener('focus',refresh);
    document.addEventListener('visibilitychange',refresh);
    return () => {
      window.removeEventListener('focus',refresh);
      document.removeEventListener('visibilitychange',refresh);
    };
  }, []);
  return {permission,requestPermission};
}

export function useNotifications() {
  const titleBlinkTimer = useRef(null);

  function stopTitleBlink() {
    if (titleBlinkTimer.current) {
      clearInterval(titleBlinkTimer.current);
      titleBlinkTimer.current = null;
    }
    document.title = PAGE_TITLE;
  }

  const startTitleBlink = useCallback((name) => {
    stopTitleBlink();
    let on = true;
    titleBlinkTimer.current = setInterval(() => {
      document.title = on ? `💬 ${name}` : PAGE_TITLE;
      on = !on;
    }, 900);
  }, []);

  const notifyUser = useCallback((fromName, content, target) => {
    playNotifSound();
    if (document.hidden) startTitleBlink(fromName);
    if (browserPermission() === 'granted') showBrowserNotif(`💬 ${fromName}`, content.slice(0,100),target);
  }, [startTitleBlink]);

  useEffect(() => {
    ensureServiceWorker(); // reloads also need the service-worker click handler
    const stop = () => stopTitleBlink();
    const onVisibility = () => { if (!document.hidden) stop(); };
    document.addEventListener('visibilitychange', onVisibility);
    window.addEventListener('focus', stop);
    return () => {
      document.removeEventListener('visibilitychange', onVisibility);
      window.removeEventListener('focus', stop);
      stopTitleBlink();
    };
  }, []);

  return { notifyUser };
}
