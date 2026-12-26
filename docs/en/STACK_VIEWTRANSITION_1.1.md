# React 19.3: local panel transition evaluation (Vikunja #49)

[Русский](https://github.com/sodanoe/messenger/blob/master/docs/STACK_VIEWTRANSITION_1.1.md) ([local](../STACK_VIEWTRANSITION_1.1.md)) · **English**

**27 Dec 2026 · Messenger 1.1.0, source commit `d1f3a775e1861fbb052336a196392d8ef66e71f9`. Decision: do not ship ViewTransition.** Measurements were taken on an isolated local build with synthetic accounts/chats and disposable PostgreSQL/Redis on loopback ports. No changes were made to the working checkout, API, database, server or delivery state. Prototype code is not part of the product.

## What we compared

As a follow-up to the [stack research](STACK_RESEARCH_1.0.md), we verified the stable `ViewTransition` and `startTransition` exports in the locked React/ReactDOM 19.3.1. The existing contact panel has a CSS entrance animation (200 ms desktop, 220 ms mobile) and contains private profile/gallery content; we deliberately did not capture it as a browser snapshot.

For the bounded, low-risk prototype we selected the **public About screen** (version, licenses, release history):

- Off — existing immediate local `screen` change, no animation.
- CSS — the same immediate local change with a decorative 120 ms public-content entrance fade/slide.
- VT — React `startTransition` only for normal About open/back actions; `ViewTransition default="none"` with 120 ms enter/exit. Only the public wrapper was named for capture. The prototype excluded the document root through CSS `view-transition-name: none !important`; no transitions on global Zustand, history, composer, ACL, sessions, unread state or chat navigation. Escape, external chat navigation and revocation remained normal urgent actions. Reduced motion, unsupported API/classes — immediate update.

Primary references: [React 19.3](https://react.dev/blog/2026/09/09/react-19-3), [ViewTransition](https://react.dev/reference/react/ViewTransition), [startTransition](https://react.dev/reference/react/startTransition). React uses the browser View Transition API, detects enter/exit and can wait for capture, fonts/images and prior animations. The implementation never called `document.startViewTransition` directly; a separate test-only browser pass observed React's calls.

## Measurements

Chrome 159 headless, desktop 1280×800 and mobile viewport 390×844; one local production Vite build, no concurrent heavy QA. Each mode/viewport: one cold open/close, three warm-up cycles and **30 measured warm open/close cycles** after the previous animation had completed. The actual browser DOM click handler initiated each sample (programmatic click, without cross-process driver delay). Readiness is click to correct visible panel DOM via MutationObserver; two requestAnimationFrame callbacks after commit provide a visual-readiness proxy, not hardware-measured first paint or INP. The p95 gate was no more than 10% and no more than 16 ms regression. All times in ms.

| Viewport | Mode | Open DOM p50/p95 | Close DOM p50/p95 | Open 2-rAF p95 | Close 2-rAF p95 |
|---|---|---:|---:|---:|---:|
| Desktop | Off | 3.50 / 4.20 | 2.85 / 3.30 | 18.30 | 18.30 |
| Desktop | CSS | 3.50 / 4.30 | 2.75 / 3.30 | 18.40 | 34.80 |
| Desktop | VT | 22.95 / 23.70 | 23.35 / 23.90 | 51.70 | 52.50 |
| Mobile | Off | 3.40 / 4.20 | 2.90 / 3.30 | 18.20 | 18.30 |
| Mobile | CSS | 3.50 / 4.00 | 2.70 / 3.30 | 18.40 | 34.80 |
| Mobile | VT | 22.50 / 23.20 | 23.15 / 23.80 | 51.60 | 51.60 |

VT was active in 30/30 measured open and close actions in both viewports. Relative to Off, p95 commit increased by **+19.5/+20.6 ms desktop and +19.0/+20.5 ms mobile** (both limits failed). CSS entrance did not cause a comparable commit slowdown. Two-rAF values vary with frame/timer alignment, so they are not precise visual presentation times. Neither of the six timing profiles reported a long task >50 ms. Cold About with its lazy chunk was approximately 291–332 ms click-to-correct-DOM (one sample each, no statistical claim). All six series retained the original Markdown draft and previous unread state.

## Safety and interaction checks

Separate Chromium desktop/mobile and WebKit iPhone 13 emulation pass with test-only browser API observation:

- Before/after snapshot update the computed root name was `none`; only the public About wrapper was named. `::view-transition-old(root)` had `animation-name: none`; React's internal zero-duration root-group operations do not establish that private DOM was captured. This browser observation is not a formal safety guarantee for arbitrary components.
- Normal keyboard Back passed. Rapid Escape → A→B→C did not resurrect an outdated screen, and A's draft survived. Native focus moved to BODY after clicks in all three modes (existing behavior; VT did not improve it); explicit keyboard focus on Back/profile worked.
- Urgent Escape during a genuinely active animation removed the panel DOM in 1.6 ms desktop, 1.6 ms mobile Chromium and 3.0 ms WebKit iPhone, **but the browser ViewTransition was still active when the DOM closed**. This does not guarantee immediate visual dismissal. At logout, login DOM appeared in about 41.7 ms and private DOM was absent, but the public ViewTransition was still active. At remote revoke, login DOM appeared in about 1351.7 ms: private DOM was absent, and the transition had already finished. Revocation arrived after the 120 ms animation; this is not proof of snapshot cancellation at revoke time.
- Reduced motion and artificially unavailable browser API: **0 ViewTransition calls**, immediate update and urgent close without an active animation. These constraints remain mandatory for future experiments.
- Axe 4.14.1: the same existing `label-content-name-mismatch` (serious) in Off/CSS/VT on Chromium desktop/mobile and Off/VT on WebKit iPhone. A separate exact-target pass identified button `._subHeader_1pv1c_297` (source `styles.subHeader` in `ProfilePanel.jsx`), visible text **“О ПРИЛОЖЕНИИ”** (“About”), aria-label **“Назад к профилю”** (“Back to profile”). This is a baseline issue, not a VT regression. Address the accessible name separately so it includes the visible text, with RU/EN and axe verification. This experiment makes no product changes.

The first run encountered an expected initial in-flight unread read acknowledgement; waiting for a stable read state allowed the entire benchmark to complete. The separate safety/axe repeat reset only fixture username login counters on its own non-default loopback Redis after an expected 429 caused by many synthetic browser profiles; production rate limits were not relaxed. All disposable containers were removed. Physical Android/iOS, real production networks, user INP and arbitrary private panel capture were not tested.

## Conclusion

Keep existing immediate local updates and existing CSS animation where it is already used. VT added roughly 20 ms to p95 readiness and did not improve focus; an active snapshot animation also survived urgent DOM closure/logout. Smoother decorative exit does not justify these costs or the additional safety complexity. **Do not merge the prototype, capture private panels or add global view-transition rules.** Revisit React VT only for a specific unsatisfactory UX that cannot be addressed with small CSS/ordinary local state, with fresh measurements and proven snapshot interruption. The existing a11y issue and reduced-motion handling in older CSS animations can be addressed separately.
