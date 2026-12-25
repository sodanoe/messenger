export const emptyChat = {
  messages: [], threadCounts: new Map(), threadRevision: 0, threadRootRevisions: new Map(), threadDirectoryRevision: 0, messageJump: null, syncCursor: null, deletedIds: new Set(), nextCursor: null, hasMore: false,
  openedUnreadToken: null, replyTo: null, pendingMedia: null, isUploading: false,
};
