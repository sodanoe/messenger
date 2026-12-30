"""Pure rich image wire schema, visible fallback and canonical storage contract."""
import itertools

import pytest
from pydantic import ValidationError

from app.schemas.ids import MAX_ENTITY_ID
from app.schemas.rich import (
    MAX_IMAGE_ALT_CODEPOINTS,
    MAX_IMAGE_CAPTION_CODEPOINTS,
    MAX_PLAIN_CODEPOINTS,
    RichDirectSendRequest,
    RichDocument,
    RichEditRequest,
    RichSendRequest,
    canonical_rich_bytes,
    decode_canonical_rich,
    plain_projection,
    rich_image_attachment_ids,
)
from app.services.rich_content import rich_trigger_token, scan_rich_mentions


def image(attachment_id=17, **metadata):
    return {"type": "image", "attachment_id": attachment_id, **metadata}


def paragraph(text=""):
    return {"type": "paragraph", "runs": [{"text": text, "marks": []}]}


def doc(*blocks):
    return RichDocument.model_validate({"blocks": list(blocks)})


def test_canonical_mixed_image_references():
    document = doc(paragraph("Hello"), image(17, caption="Привет", alt=None),
                   image(2, alt="", caption="", size="full", align="right"))
    expected = ('{"blocks":[{"runs":[{"marks":[],"text":"Hello"}],"type":"paragraph"},'
                '{"align":"center","attachment_id":17,"caption":"Привет","size":"m","type":"image"},'
                '{"align":"right","alt":"","attachment_id":2,"caption":"","size":"full","type":"image"}]}').encode()
    assert canonical_rich_bytes(document) == expected
    assert decode_canonical_rich(expected) == document
    assert plain_projection(document) == "Hello\n[Image] Привет\n[Image]"
    assert rich_image_attachment_ids(document) == (17, 2)


@pytest.mark.parametrize("size,align", list(itertools.product(("s", "m", "l", "full"), ("left", "center", "right"))))
def test_all_supported_layouts(size, align):
    document = doc(image(MAX_ENTITY_ID, size=size, align=align))
    assert document.blocks[0].size == size
    assert document.blocks[0].align == align
    assert plain_projection(document) == "[Image]"


@pytest.mark.parametrize("bad_id", [True, False, "17", 17.0, 0, -1, MAX_ENTITY_ID + 1, None])
def test_ids_strict(bad_id):
    with pytest.raises(ValidationError):
        doc(image(bad_id))


@pytest.mark.parametrize("block", [
    {"type": "image"}, image(size="auto"), image(align="middle"),
    image(src="https://example.invalid"), image(html="<img>"),
    image(url="https://example.invalid"), image(data="YWJj"),
    image(alt=1), image(caption=True), image(alt="\t"), image(alt="\n"),
    image(alt="\ud800"), image(caption="\ud800"), image(caption="\x00"), image(caption="\r"),
    image(alt="🛰" * (MAX_IMAGE_ALT_CODEPOINTS + 1)),
    image(caption="🛰" * (MAX_IMAGE_CAPTION_CODEPOINTS + 1)),
])
def test_invalid_metadata(block):
    with pytest.raises(ValidationError):
        doc(block)


def test_image_metadata_and_projection_limits():
    caption = "🛰" * MAX_IMAGE_CAPTION_CODEPOINTS
    picture = image(alt="🛰" * MAX_IMAGE_ALT_CODEPOINTS, caption=caption)
    limit = MAX_PLAIN_CODEPOINTS - len("[Image] " + caption) - 1
    assert len(plain_projection(doc(paragraph("x" * limit), picture))) == MAX_PLAIN_CODEPOINTS
    with pytest.raises(ValidationError):
        doc(paragraph("x" * (limit + 1)), picture)
    assert plain_projection(doc(image(caption="x\ny\t"))) == "[Image] x\ny\t"
    assert rich_image_attachment_ids(doc(*(image(i) for i in range(10, 0, -1)))) == tuple(range(10, 0, -1))
    with pytest.raises(ValidationError):
        doc(*(image(i) for i in range(1, 12)))
    with pytest.raises(ValidationError):
        doc(image(1), paragraph("x"), image(1))


def test_metadata_is_not_a_mention_or_webhook_source():
    picture = image(alt="@here @someone", caption="!do @channel @other")
    document = doc(picture, paragraph("!ping @alice"))
    scan = scan_rich_mentions(document, group_chat=True)
    assert scan.personal == {"alice"}
    assert not scan.groups
    assert [(item.block, item.start, item.end) for item in scan.occurrences] == [(1, 6, 12)]
    assert rich_trigger_token(document) == ""
    assert rich_trigger_token(doc(paragraph("!ping"), picture)) == "!ping"


def request(document, model=RichSendRequest, **fields):
    return model.model_validate({
        "content_format": "rich-v1",
        "rich_content": document.model_dump(),
        "client_id": "7ef67cc7-30d3-4f07-8410-4d637dd8cac9",
        **fields,
    })


@pytest.mark.parametrize("model,extra", [(RichSendRequest, {}), (RichDirectSendRequest, {"user_id": 1})])
def test_send_contract(model, extra):
    document = doc(image(17), image(9))
    assert request(document, model, media_ids=[9, 17], **extra).media_ids == [9, 17]
    assert request(doc(image(17)), model, media_id=17, **extra).media_id == 17
    for invalid in (
        {}, {"media_ids": [17]}, {"media_id": 9}, {"media_ids": [17, 9], "media_id": 17},
        {"media_ids": [17, 17, 9]}, {"media_ids": []},
        {"media_ids": [True, 17, 9]}, {"media_ids": ["9", 17]}, {"media_ids": [0, 17, 9]},
        {"media_ids": [17, 9, *range(20, 29)]},
    ):
        with pytest.raises(ValidationError):
            request(document, model, **extra, **invalid)
    assert request(doc(paragraph()), model, media_ids=list(range(1, 11)), **extra).media_ids == list(range(1, 11))
    with pytest.raises(ValidationError):
        request(doc(paragraph()), model, **extra)
    assert request(doc(paragraph("text")), model, **extra).media_ids is None


def test_edit_accepts_image_document_without_replacing_attachment_set():
    fields = {
        "content_format": "rich-v1", "rich_content": doc(image()).model_dump(),
        "expected_content_revision": "a" * 64,
    }
    assert rich_image_attachment_ids(RichEditRequest.model_validate(fields).rich_content) == (17,)
    with pytest.raises(ValidationError):
        RichEditRequest.model_validate({**fields, "media_ids": [17]})


def test_image_canonical_encryption_and_layout_only_revision():
    from app.crypto.rich import RichIntegrityError, decrypt_rich_document, encrypt_rich_document
    from app.crypto.service import encrypt_text

    document = doc(paragraph("Caption"), image(17, alt="metadata", caption="saved"))
    edited = doc(paragraph("Caption"), image(17, alt="metadata", caption="saved", size="full", align="left"))
    assert canonical_rich_bytes(document) != canonical_rich_bytes(edited)
    assert plain_projection(document) == plain_projection(edited)
    projection = encrypt_text(plain_projection(document))
    cipher = encrypt_rich_document(1, 2, 3, projection, document)
    result = decrypt_rich_document(1, 2, 3, projection, cipher)
    assert result.document == document
    next_projection = encrypt_text(plain_projection(edited))
    next_cipher = encrypt_rich_document(1, 2, 3, next_projection, edited)
    edited_result = decrypt_rich_document(1, 2, 3, next_projection, next_cipher)
    assert edited_result.document == edited
    assert result.revision != edited_result.revision
    with pytest.raises(RichIntegrityError):
        encrypt_rich_document(1, 2, 3, encrypt_text("incorrect"), document)
