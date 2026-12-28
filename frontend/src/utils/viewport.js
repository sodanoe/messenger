// Android Chrome and iOS Safari can shrink only the visual viewport when
// the keyboard opens. Do not rely on the UA or layout viewport height.
export function visibleViewport(win = window) {
  const visual = win.visualViewport;
  const normalScale = visual && Math.abs(visual.scale - 1) < 0.02;
  if (normalScale && visual.height > 0) {
    return { top: Math.max(0, visual.offsetTop || 0), height: visual.height,
      width: visual.width || win.innerWidth };
  }
  // Pinch zoom remains browser-controlled; do not reflow the app on zoom.
  return {top: 0, height: win.innerHeight, width: win.innerWidth};
}

// A touch keyboard can publish a new height before its matching pan
// offset (WebKit #237851). Only defer the first large visual-only resize
// after an editable focus. A genuine zero offset still commits within
// this small bound; desktop/layout-resizing keyboards and zoom are not held.
const KEYBOARD_PAIR_WAIT_MS = 64;
const KEYBOARD_FOCUS_WINDOW_MS = 1000;
const KEYBOARD_HEIGHT_DELTA = 80;

export function installViewport(win = window, root = document.documentElement) {
  let frame = null;
  let previous = null;
  let focusTransition = null;
  let settleTimer = null;
  const visual = win.visualViewport;

  function clearTransition() {
    focusTransition = null;
    if (settleTimer != null) win.clearTimeout(settleTimer);
    settleTimer = null;
  }
  function focusIn(event) {
    if (!visual || !win.matchMedia || !isTouchLayout(win) || !event.target?.matches?.(
      'textarea:not([readonly]):not([disabled]), input:not([readonly]):not([disabled]), [contenteditable="true"]'
    )) return;
    clearTransition();
    const geometry = previous || {...visibleViewport(win), layoutHeight:win.innerHeight};
    focusTransition = {...geometry, started:Date.now(), waiting:false};
  }
  function focusOut() {
    if (!focusTransition) return;
    clearTransition();
    schedule();
  }
  function reset() {
    clearTransition();
    schedule();
  }
  function update() {
    frame = null;
    const geometry = {...visibleViewport(win), layoutHeight:win.innerHeight};
    if (focusTransition) {
      const start = focusTransition;
      const comparable = Date.now()-start.started <= KEYBOARD_FOCUS_WINDOW_MS &&
        Math.abs(geometry.width-start.width)<2 && Math.abs(geometry.layoutHeight-start.layoutHeight)<2 &&
        visual && Math.abs(visual.scale-1)<0.02;
      const shrunk = start.height-geometry.height >= KEYBOARD_HEIGHT_DELTA;
      const sameTop = Math.abs(geometry.top-start.top)<2;
      if (comparable && shrunk && sameTop) {
        if (!start.waiting) {
          start.waiting = true;
          settleTimer = win.setTimeout(() => {
            settleTimer = null;
            focusTransition = null;
            // Re-read both values: WebKit may update offset without a second event.
            schedule();
          }, KEYBOARD_PAIR_WAIT_MS);
        }
        return;
      }
      // A paired pan, viewport restoration, real layout resize or pinch
      // is authoritative immediately; no trailing debounce of animation.
      if (!comparable || shrunk || !sameTop || start.waiting) clearTransition();
    }
    const next = [Math.round(geometry.height), Math.round(geometry.top)];
    if (previous?.height === next[0] && previous?.top === next[1]) {
      previous = {...geometry,height:next[0],top:next[1]};
      return;
    }
    previous = {...geometry,height:next[0],top:next[1]};
    root.style.setProperty('--app-height', next[0] + 'px');
    root.style.setProperty('--app-top', next[1] + 'px');
  }
  function schedule() {
    if (frame == null) frame = win.requestAnimationFrame(update);
  }
  update();
  win.addEventListener('resize', schedule);
  win.addEventListener('orientationchange', reset);
  win.addEventListener('pageshow', reset);
  win.addEventListener('focusin', focusIn);
  win.addEventListener('focusout', focusOut);
  visual?.addEventListener('resize', schedule);
  visual?.addEventListener('scroll', schedule);
  return () => {
    clearTransition();
    if (frame != null) win.cancelAnimationFrame(frame);
    win.removeEventListener('resize', schedule);
    win.removeEventListener('orientationchange', reset);
    win.removeEventListener('pageshow', reset);
    win.removeEventListener('focusin', focusIn);
    win.removeEventListener('focusout', focusOut);
    visual?.removeEventListener('resize', schedule);
    visual?.removeEventListener('scroll', schedule);
  };
}

export function isTouchLayout(win = window) {
  return win.matchMedia('(max-width: 767px), (pointer: coarse)').matches;
}
