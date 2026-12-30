# MSG-27 / global 28 — personal sidebar categories
**Design for approval; not implementation.** Baseline `4157140407b37b93e3bdf1e71e80f1651074e93c`.

## Recommended UX

Example: create “Работа”, move a project channel and a direct conversation into it, drag that category above the regular groups, collapse it when done. Nothing changes for other chat members.

- One chat can belong to at most one personal category. Categories are private, can contain any authorized channel/group/direct chat, can be empty, renamed, reordered and deleted. Deleting a category moves its chats back to their normal section; no conversation/history/membership is deleted. Ask separately before implementing multi-category tagging; it would duplicate rows and complicate unread counts.
- Preserve the existing list for users with no categories, including filters, current-chat visibility, channel catalog access and archive separation. Suggested precedence: first exclude hidden and apply filter; then Archive → Favorites → custom category → built-in Channels/Groups/Direct. The underlying category remains when favorited/archived and reappears when the chat returns. Show a short hint in the action menu (and confirmation when favoriting a categorized chat) explaining why it moved; dropping into a category must not implicitly remove favorites or unarchive. Use explicit actions for those.
- Desktop: small “New category” action in sidebar's existing create menu, visible empty categories in the unfiltered list, drag handles on category headings while in edit/reorder mode, drag chat row handle into category, clear drop targets and reset-order action. Default sections stay in their current relative order; moving built-in headers too is a separate choice. Drag cancellation and list autoscroll must not accidentally activate the context-menu path. Changing category order or destination must never accidentally open a chat, start selection, resize pane, change its role, or send messages. Escape/cancel restores previous state.
- Keep existing recency order of chats within a category by default. Optional **manual order** per category is separately confirmable: when enabled, drag a chat within the category, new chats append predictably; live incoming messages update badges/preview but do not move manually ranked rows. Favorite/built-in sections retain current sorting initially. Filtered lists can expose explicit “Move to…” but disable ambiguous reorder of a partial category list.
- Touch and keyboard: use existing ActionMenu (“Move to…”, “Remove from category”) and manage-categories list with up/down controls, visible accessible labels, focus restored to moved row or next header, live confirmation. Pointer drag is supplemental, never the only method. Mobile swipe, ordinary scroll, long-press action menu and compact 44px targets remain usable.
- Sidebar width is separate from categories. Desktop only, resize handle at sidebar edge, focusable labeled separator with numeric ARIA value, keyboard Left/Right/Home/End and double-click/reset to 320px; no animated width during pointer drag, honor reduced motion. Starting range 280–480px and at least ~420px usable conversation width; prefer more remaining chat room where available (e.g. 560px at 1024px), actual clamp based on workspace dimensions and right-panel behavior, not a second fixed CSS viewport. At smaller desktop widths hide/disable handle if no range. Mobile <768px retains full-width sidebar/chat navigation; do not save temporary clamp or mobile width. Never resize across two panes or break open thread/admin view.

## Existing reusable architecture

- `ChatList.jsx` is the renderer and action controller; `utils/chatListFilters.js` is a deterministic filter/partition helper. Extend the helper with a pure category projection; reuse existing row, accessibility semantics, unread badge calculation, disclosure, ActionMenu and current-selected-visible-on-collapse behavior. Keep the UI independent from message lifecycle and chat routing.
- `utils/sidebarPreferences.js` already validates five account-keyed, device-local collapsed built-in sections; `ChatList` is keyed by verified account. Add versioned local preference with validated custom ID namespace (e.g. cat:<positive ID>) and prune stale local collapsed keys after category state is confirmed. No local store of chat names/order as source of truth.
- `ChatPage.jsx` owns the desktop workspace; `ChatPage.module.css` has 1920px centered cap and mobile 767px breakpoint; `Sidebar.module.css` is fixed 320px desktop/100% mobile. Put one width preference and one resize controller at workspace level so every `Sidebar` screen (chat list, settings, catalogs, inbox) receives the same CSS variable. Use actual container geometry, safe areas and right overlay/contact behavior. Existing `isTouchLayout`, viewport utilities and scroll/resize observers are candidates to reuse. Drag state is ephemeral; persist desired width only on completed action.
- ChatMember already has per-user favorite/hidden/notification settings. Categories similarly belong to a user, not shared chat metadata or channel ownership. Server account preference pattern exists (font size; authenticated /users/me), while favorite uses per-chat mutation. Do not mix layout preferences and membership authority.

## Proposed persistence / API boundaries (after approval)

| Data | Authority |
|---|---|
| Category definition, immutable ID, normalized title, position, preference revision | Server, per account; sync after sign-in and whole-layout invalidation |
| Optional chat assignment / manual rank | Server, per authorized membership; enforce category owner and membership at every write; remove on membership deletion, never grant access |
| Collapse state / desired width | Validated local device preference, namespaced by verified account; no sync or server traffic while resizing |
| Pending drag/hover / effective clamped width | Component memory only |

Prefer normalized category table and relation to existing membership (one assignment per member), not arbitrary nested user JSON containing unbounded chat IDs. All endpoints are account-scoped, bounded (proposal max 30 categories, trimmed nonempty name 1–40 chars), versioned updates with exact revision or conflict response; verify uniqueness rules case-insensitively and cap full-order request. A move/reorder operates atomically on stable IDs, validates no unknown/duplicate IDs, preserves current state on conflict and refreshes the category projection without replacing newer chat activity. Membership deletion/archive/hidden state are not overridden by layout mutations. Category deletion clears assignments transactionally, does not delete membership. Coalesce repeated edit requests where safe, serialize order mutations, respect rate-limit/retry feedback; server emits account-only invalidation and/or client refetch on focus/reconnect (no names of personal categories broadcast into chat events). Older clients omit new category projection and keep current built-in sections; avoid mandatory changes to existing chat response or favorite endpoint.

Store category state in a separate preference slice keyed by verified account/session, not an aggressively rewritten chats array. Optimistic changes may be rolled back on failure, but stale responses/session switches must never apply to a new account. Use explicit category endpoint or additive projection and narrow merge. No category authority from client storage.

## Staged cards, contingent on approval

1. **Sidebar width only** — device/account-local desired width, clamping, keyboard and pointer handle, mobile unchanged. Can be delivered independently.
2. **Personal category model and list projection** — migration, authenticated CRUD, one membership assignment, no duplicates, sync, pure partition tests; default UI unchanged until categories exist.
3. **Category management and “Move to…”** — creation/rename/delete/reorder through buttons and menus, accessible desktop/mobile, stale/conflict feedback, keyboard-only workflow.
4. **Drag and drop + optional manual chat ordering** — dedicated handles, canceled/drop/filter behavior, live updates and cross-device revision conflicts. Ship manual order only if approved as distinct from category order.
5. **Integration and regression** — test local stack with synthetic accounts, no production changes; verify old no-category behavior and backwards-compatible clients.

## Definition of done and verification

* Pure JS tests: every authorized visible chat appears at most once; hidden, favorites, archive, category deletion/rejoin, unread/filter semantics, current-chat retention when collapsed, empty categories, stable sort ties, recency/manual mode; malformed preferences and account switch never mix data. Width clamp, reset, invalid number, storage failure, temporary narrow viewport and restored desktop desired width.
* DB/API tests: create/edit/delete/order/move for owner; membership revoked, invalid IDs/duplicates/order revision/conflict, same names/caps, concurrent moves/renames/deletion, old clients; foreign accounts cannot read or modify another member's category. Existing chat and unread behavior unchanged.
* Actual browser: 320/360/390px touch and 768/1024/1440/1920px desktop, long titles, high unread badges, text-size variants, zoom, keyboard navigation, scroll vs long press/drag, Escape with active drag, cross-device simultaneous changes, refresh, account switch; all row actions remain reachable and no horizontal overflow. Existing browser `sidebar_compact.py` measures targets/layout, plus `mobile_viewport.py`, `profile_navigation.py` and history/threads tests. Width modifications must preserve current message anchor, open composer/text, menus, right panel/threads, admin focus and return path.
* Accessibility: dedicated reorder controls support keyboard and touch, visible focus, screen-reader announcements not just color or native HTML drag. Empty category actionable. Category deletion verified never deletes messages or membership.
* Existing baseline `tests/client/sidebar_preferences.test.mjs` and `tests/client/conversations.test.mjs` (includes default partition tests) run before changes. No DB/browser deployment in design step. Actual browser results required later.

## Approval decision

Confirm before implementation:
1. Width resize first, independent of categories.
2. Private **one category per chat**, categories ordered manually while chats remain recent-first.
3. Confirm whether built-in sections should also be draggable; add manual ordering of chats only if needed; device-local width/collapse, synchronized category names/assignment/order across profiles.

No runtime edits, schema migrations, production action or board closure until separate approval.

Independent GLM-5.4 High review, account 2, completed in 98.47s with 8196 tokens (3464 reasoning). Incorporated dynamic disclosure key trap, favorite visibility UX, separator accessibility, reset, auto-scroll and request coalescing. Its proposed account-wide collapsed-state sync and whole-document last-write-wins were not adopted: current collapsed device-local behavior is intentional, and normalized membership ownership with revision conflicts is safer for concurrent edits. Chat PK is globally unique in the current schema; type+ID remain useful for frontend row identity, not proof of distinct ID namespaces.
