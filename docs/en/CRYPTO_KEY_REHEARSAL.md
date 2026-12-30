# MSG-78 – offline encryption-key rehearsal (design only)

This is an inventory and acceptance plan, **not an operator rotation procedure**. No live database, backup, account, key material, secret store, or service is required for this work. The current patch adds no migration, key ring, command, or runtime writer. It must not be used to change a deployed environment. MSG-78 remains open until the separate disposable-database rehearsal and its review are complete.

## Inventory and boundaries

The current application uses one configured encryption master for multiple purposes. Existing ciphertext format markers identify the encryption **format**, not a master-key generation. A different configured master is not a compatible replacement for persisted ciphertext.

| Storage | Current purpose | Required preservation in a future rehearsal |
|---|---|---|
| `chat_messages.content_encrypted` | Legacy Markdown content and server-derived rich plain projection; AES-GCM envelope without a key-generation label | All affected rows, including archived conversations, thread replies and retained deleted messages; exact visible content and application identifiers |
| `chat_messages.rich_content_encrypted` | Canonical rich document, separately derived encryption key; format marker `rv1:` | Content format, full canonical document including inline image references and layout, original message/chat/sender association, consistent new projection/document pair |
| `user_totp.ciphertext` | Active TOTP seed, account/credential-bound encrypted envelope with format marker `v1:` | Existing authenticator enrollment, credential ID and security metadata, especially last accepted step |
| `totp_pending.ciphertext` | Optional encrypted candidate seed for short-lived setup/replacement/recovery | Explicit disposition of pending flows; never interpret missing, unreadable or intentionally expired pending state as successful enrollment |
| `outgoing_webhooks.secret_encrypted` | Outgoing webhook signing secret; same text encryption format as legacy message content | Existing signing identity, associated hook metadata, delivery history and outbox state; rehearsal uses synthetic records and no network destination |

A rich document is integrity-bound both to its original row identifiers and the encrypted projection. A future paired replacement must preserve their consistency within the same database update and retain the existing constraints. Re-encryption will produce a different opaque rich content revision even when visible content is unchanged. The design must account for clients holding that older revision; stale edit requests must not overwrite data. Message identities, ordering, authored timestamps, references, attachments, historical delivery and read state are not encryption metadata and must remain intact.

The existing readiness checks sample legacy text/outgoing signing material and active TOTP/rich data; the existing full candidate checks enumerate active TOTP and rich documents. A successful sample does not establish full encrypted-field inventory coverage. The separate rehearsal requires full coverage of each applicable inventory category, with aggregate results only.

### Digests are not encrypted values

- `totp_backup_codes.digest` is a keyed, one-way backup-code digest derived from the configured master. `totp_pending.backup_digests` and recovery-proof digest state are also master-dependent. Original codes are not stored. They cannot be treated as ciphertext or transparently transformed to an equivalent digest under a different key.
- Password bcrypt hashes, personal recovery SHA-256 digests, incoming webhook and bot token SHA-256 hashes, and ordinary ticket hashes are not ciphertext under this encryption master. Their independent security policies remain in force. Do not blanket-convert columns merely because they contain a hash or digest.
- The JWT signing key is a separate security concern and should not be combined with this rehearsal.

For a **routine, non-compromise** encryption-master change, the proposed policy is explicit versioning of backup-digest verification independently of ciphertext key versions: an existing digest remains tied to its historical verification generation until replaced through normal authenticated backup-code management. An independent retained verification key is distinct from retaining broad privileges to decrypt all old ciphertext. No backup-code plaintext is recoverable or exported. An alternative is an explicitly approved user enrollment/reissue policy that ensures users retain an access path before older backup digests are retired. Neither policy is implemented or authorized here.

A **suspected-key-compromise** event is not an ordinary maintenance rotation and needs a separately approved incident-response decision about factor and recovery state. Do not promise that historical digests remain suitable in that case, silently invalidate a user's last recovery means, or weaken MFA.

Short-lived pending factor flows and login exchanges require an explicit policy in any future cutover. The proposal is to avoid migrating partially completed authentication proofs; only a deliberate, authorized maintenance action may expire them and explain the need to restart authentication. This synthetic plan makes no changes to those records.

## Proposed key-versioning architecture (not implemented)

- Distinguish an encryption format version from a non-secret key-generation identifier. Use bounded, explicit metadata for each encrypted domain; rich projection and canonical document form one logical revision. Existing unlabelled ciphertext is assigned a single documented legacy generation only in an explicit schema transition.
- Preserve domain separation and existing integrity checks. Future readers must know the generation associated with a value, rather than silently accepting ambiguous or unknown generation labels.
- Keep the independent backup-digest policy and its metadata separate from message and TOTP seed ciphertext. Do not embed secret key material or plaintext in database rows, migrations, logs, metrics, or deployment artifacts.
- Writer generation changes require a separate reviewed implementation, compatibility gate, and an exclusive maintenance boundary. No mixed-version workers should be assumed compatible without proof. Register or select the correct generation using established secret management; no implementation or live commands are supplied here.
- Treat old backups, their required keys, retention, access restrictions, and disposal as an associated policy; a successful current-generation check does not imply old backup compatibility.

## Disposable-only acceptance gates

A bounded unit fixture can establish encryption format compatibility and the logical equality of independently generated synthetic snapshots. It does **not** establish a database conversion, migration, key-ring implementation, or rollback procedure.

A future, separately approved disposable rehearsal must demonstrate:

1. Inventory coverage: seeded synthetic legacy messages, rich documents with text and inline media, thread/archived records, synthetic signing material, active TOTP enrollment and pending/auth metadata, unrelated one-way credential rows, and empty-data cases.
2. All security metadata accounted for, with exact application-level preservation assertions and an explicit policy outcome for keyed backup digests and pending authentication flows.
3. One coherent all-or-nothing candidate outcome. A paired rich update must satisfy existing database integrity constraints. Candidate data and key-generation metadata must agree before it is considered eligible for readiness. Partial conversion is not an accepted state. No plaintext or secret material persists in a staging table, temporary export, or report.
4. A rollback proof on **synthetic copies only**: original snapshot remains unchanged and readable with its original synthetic configuration; the candidate is independently validated. A failed gate preserves the original and prevents candidate promotion. The report contains only category counts and pass/fail results, not ciphertext, seeds, signing secrets, codes, key bytes, or per-user identifiers.
5. Application checks covering Markdown/rich read and edit revision semantics, normal TOTP continuity, preserved signing identity without external calls, stable reference/read/delivery state, independently restored backups according to the agreed policy, and full encrypted-field verification beyond readiness samples.
6. Independent review of the proposed actual implementation and explicit operator approval before any production change. Operational execution, backup handling and real key custody are outside this card's current work.

**Status:** inventory and in-memory synthetic semantic fixture only; no durable key-versioning implementation, no database conversion, no backup tested and no operational approval. Keep the card open.
