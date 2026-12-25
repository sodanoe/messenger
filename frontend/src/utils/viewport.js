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

export function installViewport(win = window, root = document.documentElement) {
  let frame = null;
  let previous = null;
  const visual = win.visualViewport;
  function update() {
    frame = null;
    const {height, top} = visibleViewport(win);
    const next = [Math.round(height), Math.round(top)];
    if (previous?.[0] === next[0] && previous?.[1] === next[1]) return;
    previous = next;
    root.style.setProperty('--app-height', next[0] + 'px');
    root.style.setProperty('--app-top', next[1] + 'px');
  }
  function schedule() {
    if (frame == null) frame = win.requestAnimationFrame(update);
  }
  update();
  win.addEventListener('resize', schedule);
  win.addEventListener('orientationchange', schedule);
  win.addEventListener('pageshow', schedule);
  visual?.addEventListener('resize', schedule);
  visual?.addEventListener('scroll', schedule);
  return () => {
    if (frame != null) win.cancelAnimationFrame(frame);
    win.removeEventListener('resize', schedule);
    win.removeEventListener('orientationchange', schedule);
    win.removeEventListener('pageshow', schedule);
    visual?.removeEventListener('resize', schedule);
    visual?.removeEventListener('scroll', schedule);
  };
}

export function isTouchLayout(win = window) {
  return win.matchMedia('(max-width: 767px), (pointer: coarse)').matches;
}
