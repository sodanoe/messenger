"""MSG-78: in-memory synthetic semantic fixture, never a rotation utility.

Independently create two fixtures from fixed, non-secret test values. Verify
their own configured synthetic generation; no production configuration, DB,
backup, network, filesystem secrets or copied ciphertext are involved.
"""
from contextlib import contextmanager
from dataclasses import dataclass

import pytest

from app.core.config import settings
from app.crypto import rich, service, totp
from app.models import Base
from app.schemas.rich import RichDocument, canonical_rich_bytes, plain_projection
from app.services.password_recovery_store import recovery_digest


@pytest.fixture
def synthetic_generation(monkeypatch):
    @contextmanager
    def select(label: str):
        # The only keys in this fixture are literal test values. Do not fetch
        # a key by generation label or accept any caller-supplied key material.
        key = {"fixture-one": "a1" * 32, "fixture-two": "b2" * 32}[label]
        with monkeypatch.context() as patches:
            patches.setattr(settings, "CRYPTO_KEY", key)
            service._get_key.cache_clear()
            rich._rich_key.cache_clear()
            totp._key.cache_clear()
            try:
                yield
            finally:
                service._get_key.cache_clear()
                rich._rich_key.cache_clear()
                totp._key.cache_clear()

    return select


@dataclass(frozen=True)
class SyntheticValues:
    markdown: str = "Synthetic message\nSecond line"
    signing_value: str = "not-a-real-webhook-signing-secret"
    active_seed: str = "A" * 32
    pending_seed: str = "B" * 32
    account_id: int = 17
    message_id: int = 22
    chat_id: int = 8
    credential_id: str = "fixture-active"
    candidate_id: str = "fixture-pending"
    attachment_id: int = 13
    backup_code: str = "msng_2fa_" + "Z" * 24
    personal_code: str = "synthetic-personal-recovery-fixture"


def document(values):
    return RichDocument.model_validate({"blocks": [
        {"type": "paragraph", "runs": [{"text": "Synthetic rich text", "marks": []}]},
        {"type": "image", "attachment_id": values.attachment_id, "size": "l",
         "align": "right", "alt": "Test image", "caption": "Synthetic caption"},
        {"type": "paragraph", "runs": [{"text": "After image", "marks": []}]},
    ]})


def test_each_fixture_generation_preserves_visible_and_security_values(synthetic_generation):
    """Not a conversion: the two in-memory snapshots start from known test values."""
    values = SyntheticValues()
    canonical = document(values)
    projection = plain_projection(canonical)
    revisions = []

    for label in ("fixture-one", "fixture-two"):
        with synthetic_generation(label):
            legacy = service.encrypt_text(values.markdown)
            encrypted_projection = service.encrypt_text(projection)
            rich_payload = rich.encrypt_rich_document(
                values.message_id, values.chat_id, values.account_id,
                encrypted_projection, canonical,
            )
            signing = service.encrypt_text(values.signing_value)
            seed = totp.encrypt_seed(values.account_id, values.credential_id, values.active_seed)
            pending = totp.encrypt_seed(values.account_id, values.candidate_id, values.pending_seed)
            assert service.decrypt_text(legacy) == values.markdown
            assert service.decrypt_text(service.encrypt_text("")) == ""
            assert service.decrypt_text(signing) == values.signing_value
            decoded = rich.decrypt_rich_document(
                values.message_id, values.chat_id, values.account_id,
                encrypted_projection, rich_payload,
            )
            assert decoded.projection == projection
            assert canonical_rich_bytes(decoded.document) == canonical_rich_bytes(canonical)
            assert decoded.document.blocks[1].attachment_id == values.attachment_id
            assert decoded.document.blocks[1].align == "right"
            assert decoded.document.blocks[1].size == "l"
            revisions.append(decoded.revision)
            assert totp.decrypt_seed(values.account_id, values.credential_id, seed) == values.active_seed
            assert totp.decrypt_seed(values.account_id, values.candidate_id, pending) == values.pending_seed

    # CAS revisions are opaque ciphertext-bound revisions, not a content hash.
    assert revisions[0] != revisions[1]


def test_backup_digest_policy_differs_from_independent_recovery_digest(synthetic_generation):
    values = SyntheticValues()
    backup_digests, personal_digests = [], []
    for label in ("fixture-one", "fixture-two"):
        with synthetic_generation(label):
            backup_digests.append(totp.backup_digest(
                values.account_id, values.credential_id, values.backup_code,
            ))
            personal_digests.append(recovery_digest(values.personal_code))

    assert all(value is not None and len(value) == 64 for value in backup_digests)
    assert backup_digests[0] != backup_digests[1]
    assert personal_digests[0] == personal_digests[1]


def test_documented_encrypted_column_inventory_matches_model_metadata():
    # Catch newly added conventionally named encrypted columns during the
    # future inventory review. No database or application records are read.
    found = {
        (table.name, column.name)
        for table in Base.metadata.tables.values()
        for column in table.columns
        if column.name.endswith("_encrypted") or column.name == "ciphertext"
    }
    assert found == {
        ("chat_messages", "content_encrypted"),
        ("chat_messages", "rich_content_encrypted"),
        ("user_totp", "ciphertext"),
        ("totp_pending", "ciphertext"),
        ("outgoing_webhooks", "secret_encrypted"),
    }
