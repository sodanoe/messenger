"""Canonical, bounded rich-v1 content; no HTML, offsets, or client projection."""
from __future__ import annotations

import ipaddress
import json
import re
import unicodedata
from typing import Annotated, Literal, Self
from urllib.parse import urlsplit
from uuid import UUID

import idna
from pydantic import BaseModel, ConfigDict, Field, StrictStr, field_validator, model_validator

from app.schemas.common import ApiResponse
from app.schemas.ids import MAX_ENTITY_ID


RICH_FORMAT = "rich-v1"
MARKDOWN_FORMAT = "markdown-v1"
MAX_PLAIN_CODEPOINTS = 32768
MAX_CANONICAL_BYTES = 192 * 1024
MAX_RAW_HTTP_BYTES = 512 * 1024
MAX_BLOCKS = 256
MAX_LIST_ITEMS = 256
MAX_RUNS = 1024
MAX_MARKS = 5
MAX_LINK_RUNS = 128
MAX_MENTION_OCCURRENCES = 256
MAX_IMAGE_REFS = 10
MAX_IMAGE_ALT_CODEPOINTS = 256
MAX_IMAGE_CAPTION_CODEPOINTS = 1024
MAX_HREF_CODEPOINTS = 2048
MAX_TITLE_CODEPOINTS = 256
MAX_LANGUAGE_ASCII = 32
MAX_JSON_DEPTH = 16
MARK_ORDER = {name: index for index, name in enumerate(("bold", "italic", "strike", "code", "link"))}
_BIDI = frozenset("\u061c\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069")
_LANGUAGE = re.compile(r"[a-z0-9_+\-]{1,32}", re.ASCII)


class RichJSONError(ValueError):
    """Sanitized malformed JSON; no user-controlled values in the error."""


class RichJSONTooLarge(RichJSONError):
    pass


def strict_rich_json(data: bytes, *, max_bytes: int = MAX_RAW_HTTP_BYTES):
    """Bound bytes/depth before JSON parser; reject duplicate keys/constants."""
    if len(data) > max_bytes:
        raise RichJSONTooLarge("Rich JSON is too large")
    depth = 0
    in_string = escaped = False
    # Delimiters are ASCII; scanning UTF-8 bytes is safe outside quoted strings.
    for byte in data:
        if in_string:
            if escaped:
                escaped = False
            elif byte == 0x5C:
                escaped = True
            elif byte == 0x22:
                in_string = False
            continue
        if byte == 0x22:
            in_string = True
        elif byte in (0x7B, 0x5B):
            depth += 1
            if depth > MAX_JSON_DEPTH:
                raise RichJSONError("Rich JSON nesting exceeds the limit")
        elif byte in (0x7D, 0x5D):
            depth -= 1
            if depth < 0:
                raise RichJSONError("Invalid rich JSON")

    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise RichJSONError("Duplicate JSON key")
            result[key] = value
        return result

    def constant(_value):
        raise RichJSONError("Invalid JSON constant")

    try:
        # Explicit UTF-8, not json.loads(bytes) auto-detecting UTF-16/32.
        return json.loads(data.decode("utf-8", errors="strict"),
                          object_pairs_hook=pairs, parse_constant=constant)
    except RichJSONError:
        raise
    except (ValueError, RecursionError, UnicodeError):
        raise RichJSONError("Invalid rich JSON") from None


def _scalar_text(value: str, *, body: bool) -> str:
    try:
        value.encode("utf-8", errors="strict")  # reject isolated surrogates
    except UnicodeError:
        raise ValueError("Invalid Unicode scalar text") from None
    if any(unicodedata.category(char) == "Cc" and (not body or char not in "\t\n")
           for char in value):
        raise ValueError("Invalid text control character")
    return value


def validate_rich_href(value: str) -> str:
    """Strict absolute navigation targets, no canonical URL rewrite or fetch."""
    _scalar_text(value, body=False)
    if (not value or any(char.isspace() or char in '<>"\\' or char in _BIDI or char == "\ufeff" for char in value)
            or not re.match(r"^(?:https?://|mailto:)", value, re.IGNORECASE | re.ASCII)):
        raise ValueError("Invalid link destination")
    try:
        url = urlsplit(value)
        if url.scheme.lower() == "mailto":
            if (url.netloc or not url.path or url.path.startswith("/")
                    or re.search(r"%0[ad]", value, re.IGNORECASE | re.ASCII)):
                raise ValueError("Invalid link destination")
            return value
        if url.scheme.lower() not in ("http", "https") or not url.netloc:
            raise ValueError("Invalid link destination")
        # Parse the raw authority first. Never accept a repaired browser URL.
        authority = re.match(r"^https?://([^/?#]+)", value, re.IGNORECASE | re.ASCII)
        if not authority:
            raise ValueError("Invalid link destination")
        raw_host_port = authority[1]
        if raw_host_port.startswith("["):
            addr = re.fullmatch(r"\[([0-9A-Fa-f:.]+)\](?::([0-9]+))?", raw_host_port)
            if not addr:
                raise ValueError("Invalid link destination")
            ipaddress.IPv6Address(addr[1])
            port_text = addr[2]
        else:
            addr = re.fullmatch(r"([A-Za-z0-9.-]+)(?::([0-9]+))?", raw_host_port)
            if not addr:
                raise ValueError("Invalid link destination")
            raw_host, port_text = addr[1], addr[2]
            name = raw_host.removesuffix(".")
            if not name or len(name) > 253:
                raise ValueError("Invalid link destination")
            last = name.rsplit(".", 1)[-1]
            if re.fullmatch(r"(?:[0-9]+|0[xX][0-9A-Fa-f]*)", last):
                # WHATWG treats numeric and hexadecimal tail labels as IPv4;
                # permit only literal canonical four-octet dotted decimal.
                if str(ipaddress.IPv4Address(raw_host)) != raw_host:
                    raise ValueError("Invalid link destination")
            else:
                labels = name.split(".")
                if any(not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?", label)
                       for label in labels):
                    raise ValueError("Invalid link destination")
                # Validate explicit punycode, not arbitrary Unicode host repair.
                idna.encode(name.lower(), uts46=True, std3_rules=True)
                for label in labels:
                    if label.lower().startswith("xn--"):
                        decoded = idna.decode(label.lower())
                        if any(char != "-" and unicodedata.category(char)[0] not in "LMN" for char in decoded):
                            raise ValueError("Invalid link destination")
        if port_text is not None and (len(port_text) > 5 or not 1 <= int(port_text) <= 65535):
            raise ValueError("Invalid link destination")
    except (ValueError, UnicodeError, idna.IDNAError):
        raise ValueError("Invalid link destination") from None
    return value


class RichModel(BaseModel):
    # All request objects, including nested marks/items, reject unknown fields
    # and coercion. No raw HTML, URL-bearing image source, or fallback parser.
    model_config = ConfigDict(extra="forbid", strict=True, revalidate_instances="always")


class StyleMark(RichModel):
    type: Literal["bold", "italic", "strike", "code"]


class LinkMark(RichModel):
    type: Literal["link"]
    href: StrictStr = Field(min_length=1, max_length=MAX_HREF_CODEPOINTS)
    title: StrictStr | None = Field(default=None, max_length=MAX_TITLE_CODEPOINTS)

    @field_validator("href")
    @classmethod
    def safe_href(cls, value: str) -> str:
        return validate_rich_href(value)

    @field_validator("title")
    @classmethod
    def safe_title(cls, value: str | None) -> str | None:
        return _scalar_text(value, body=False) if value is not None else None


RichMark = Annotated[StyleMark | LinkMark, Field(discriminator="type")]


class RichRun(RichModel):
    text: StrictStr = Field(max_length=MAX_PLAIN_CODEPOINTS)
    marks: list[RichMark] = Field(max_length=MAX_MARKS)

    @field_validator("text")
    @classmethod
    def valid_text(cls, value: str) -> str:
        return _scalar_text(value, body=True)

    @field_validator("marks")
    @classmethod
    def canonical_marks(cls, marks: list[RichMark]) -> list[RichMark]:
        kinds = {mark.type for mark in marks}
        if len(kinds) != len(marks) or {"link", "code"} <= kinds:
            raise ValueError("Invalid rich mark combination")
        return sorted(marks, key=lambda mark: MARK_ORDER[mark.type])


class RichParagraph(RichModel):
    type: Literal["paragraph"]
    runs: list[RichRun] = Field(max_length=MAX_RUNS)


class RichListItem(RichModel):
    runs: list[RichRun] = Field(max_length=MAX_RUNS)


class RichBulletList(RichModel):
    type: Literal["bullet_list"]
    items: list[RichListItem] = Field(min_length=1, max_length=MAX_LIST_ITEMS)


class RichOrderedList(RichModel):
    type: Literal["ordered_list"]
    start: int = Field(strict=True, ge=1, le=999999999)
    items: list[RichListItem] = Field(min_length=1, max_length=MAX_LIST_ITEMS)


class RichCodeBlock(RichModel):
    type: Literal["code_block"]
    text: StrictStr = Field(max_length=MAX_PLAIN_CODEPOINTS)
    language: StrictStr | None = Field(default=None, max_length=MAX_LANGUAGE_ASCII)

    @field_validator("text")
    @classmethod
    def valid_text(cls, value: str) -> str:
        return _scalar_text(value, body=True)

    @field_validator("language")
    @classmethod
    def safe_language(cls, value: str | None) -> str | None:
        if value is not None and not _LANGUAGE.fullmatch(value):
            raise ValueError("Invalid code language")
        return value


# Same INTEGER primary-key domain as EntityId, but coercion is forbidden.
StrictEntityId = Annotated[int, Field(strict=True, ge=1, le=MAX_ENTITY_ID)]


class RichImageBlock(RichModel):
    """Only a reference to a message-owned media record, never a URL/source.

    Authorization and image type verification belong to the send/edit writer.
    Presentation metadata can never increase the decoded file dimensions.
    """

    type: Literal["image"]
    attachment_id: StrictEntityId
    size: Literal["s", "m", "l", "full"] = "m"
    align: Literal["left", "center", "right"] = "center"
    alt: StrictStr | None = Field(default=None, max_length=MAX_IMAGE_ALT_CODEPOINTS)
    caption: StrictStr | None = Field(default=None, max_length=MAX_IMAGE_CAPTION_CODEPOINTS)

    @field_validator("alt")
    @classmethod
    def safe_alt(cls, value: str | None) -> str | None:
        return _scalar_text(value, body=False) if value is not None else None

    @field_validator("caption")
    @classmethod
    def safe_caption(cls, value: str | None) -> str | None:
        return _scalar_text(value, body=True) if value is not None else None


RichBlock = Annotated[
    RichParagraph | RichBulletList | RichOrderedList | RichCodeBlock | RichImageBlock,
    Field(discriminator="type"),
]


def rich_image_attachment_ids(document: RichDocument) -> tuple[int, ...]:
    """References in document order; the document validator rejects duplicates."""
    return tuple(block.attachment_id for block in document.blocks if isinstance(block, RichImageBlock))


def _image_projection(block: RichImageBlock) -> str:
    # Language-neutral fallback; never expose storage path, URL or media ID.
    return f"[Image] {block.caption}" if block.caption else "[Image]"



def _canonical_runs(runs: list[RichRun]) -> list[RichRun]:
    # Group pieces then join once, avoiding quadratic concatenation.
    groups: list[tuple[list[RichMark], list[str]]] = []
    for run in runs:
        if not run.text:
            continue
        if groups and groups[-1][0] == run.marks:
            groups[-1][1].append(run.text)
        else:
            groups.append((run.marks, [run.text]))
    return [RichRun(text="".join(pieces), marks=marks) for marks, pieces in groups]


class RichDocument(RichModel):
    blocks: list[RichBlock] = Field(min_length=1, max_length=MAX_BLOCKS)

    @model_validator(mode="after")
    def canonicalize(self) -> Self:
        raw_runs = raw_items = raw_links = 0
        image_ids = rich_image_attachment_ids(self)
        if len(image_ids) > MAX_IMAGE_REFS or len(set(image_ids)) != len(image_ids):
            raise ValueError("Invalid image references")
        # Check aggregate counts BEFORE dropping empty runs or merging marks.
        for block in self.blocks:
            if isinstance(block, (RichCodeBlock, RichImageBlock)):
                continue
            if isinstance(block, RichParagraph):
                blocks = [block.runs]
            else:
                raw_items += len(block.items)
                blocks = [item.runs for item in block.items]
            for runs in blocks:
                raw_runs += len(runs)
                raw_links += sum(any(mark.type == "link" for mark in run.marks) for run in runs)
        if raw_runs > MAX_RUNS or raw_items > MAX_LIST_ITEMS or raw_links > MAX_LINK_RUNS:
            raise ValueError("Rich document exceeds structural limits")

        if _projection_length(self) > MAX_PLAIN_CODEPOINTS:
            raise ValueError("Rich document exceeds visible text limit")
        normalized = []
        for block in self.blocks:
            if isinstance(block, RichParagraph):
                normalized.append(block.model_copy(update={"runs": _canonical_runs(block.runs)}))
            elif isinstance(block, (RichCodeBlock, RichImageBlock)):
                normalized.append(block)
            else:
                normalized.append(block.model_copy(update={
                    "items": [item.model_copy(update={"runs": _canonical_runs(item.runs)}) for item in block.items],
                }))
        self.blocks = normalized
        # Bound occurrence metadata before any resolver, even repeated tokens
        # naming one user. Direct grammar is a conservative superset of group
        # grammar, so the document contract is independent of its destination.
        from app.services.rich_content import scan_rich_mentions
        scan_rich_mentions(self, group_chat=False)
        if len(canonical_rich_bytes(self)) > MAX_CANONICAL_BYTES:
            raise ValueError("Rich document exceeds serialized byte limit")
        return self


def run_text(runs: list[RichRun]) -> str:
    return "".join(run.text for run in runs)


def _projection_length(document: RichDocument) -> int:
    # Count before joining, not allocating a giant projection on invalid input.
    length = len(document.blocks) - 1
    for block in document.blocks:
        if isinstance(block, RichImageBlock):
            length += len(_image_projection(block))
        elif isinstance(block, RichCodeBlock):
            length += len(block.text)
        elif isinstance(block, RichParagraph):
            length += sum(len(run.text) for run in block.runs)
        else:
            length += len(block.items) - 1
            length += sum(len(run.text) for item in block.items for run in item.runs)
    return length


def plain_projection(document: RichDocument) -> str:
    """Literal visible text and safe image placeholders, separated by LF."""
    blocks = []
    for block in document.blocks:
        if isinstance(block, RichImageBlock):
            blocks.append(_image_projection(block))
        elif isinstance(block, RichCodeBlock):
            blocks.append(block.text)
        elif isinstance(block, RichParagraph):
            blocks.append(run_text(block.runs))
        else:
            blocks.append("\n".join(run_text(item.runs) for item in block.items))
    return "\n".join(blocks)


def canonical_rich_bytes(document: RichDocument) -> bytes:
    return json.dumps(document.model_dump(mode="json", exclude_none=True),
                      ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def decode_canonical_rich(data: bytes) -> RichDocument:
    """Storage is canonical, not just structurally valid, and strictly capped."""
    document = RichDocument.model_validate(strict_rich_json(data, max_bytes=MAX_CANONICAL_BYTES))
    if canonical_rich_bytes(document) != data:
        raise RichJSONError("Noncanonical stored rich document")
    return document


# Write routes deliberately separate from legacy Markdown. No client projection.
class RichSendBase(RichModel):
    content_format: Literal["rich-v1"]
    rich_content: RichDocument
    client_id: UUID = Field(strict=False)
    media_id: StrictEntityId | None = None
    media_ids: list[StrictEntityId] | None = Field(default=None, min_length=1, max_length=MAX_IMAGE_REFS)

    @model_validator(mode="after")
    def require_content_or_media(self) -> Self:
        if self.media_ids is not None:
            if self.media_id is not None or len(set(self.media_ids)) != len(self.media_ids):
                raise ValueError("Invalid media IDs")
        declared_ids = self.media_ids if self.media_ids is not None else (
            [self.media_id] if self.media_id is not None else []
        )
        if not set(rich_image_attachment_ids(self.rich_content)).issubset(declared_ids):
            raise ValueError("Image references require message attachments")
        if not plain_projection(self.rich_content).strip() and not declared_ids:
            raise ValueError("Rich message requires visible text or attachment")
        return self


class RichSendRequest(RichSendBase):
    reply_to_id: StrictEntityId | None = None
    thread_root_id: StrictEntityId | None = None


class RichDirectSendRequest(RichSendBase):
    user_id: StrictEntityId


class RichEditRequest(RichModel):
    content_format: Literal["rich-v1"]
    rich_content: RichDocument
    expected_content_revision: StrictStr = Field(pattern=r"^[0-9a-f]{64}$", min_length=64, max_length=64)

    @model_validator(mode="after")
    def require_content(self) -> Self:
        if not plain_projection(self.rich_content).strip():
            raise ValueError("Rich edit requires visible text")
        return self


class RichMentionResponse(ApiResponse):
    block: int
    item: int | None
    start: int
    end: int
    kind: Literal["user", "group"]
    username: str
    user_id: int | None = None
    group: Literal["here", "channel"] | None = None


class RichMessageFields(ApiResponse):
    # Only populated for rich rows; an unavailable document never receives CAS.
    content_format: Literal["rich-v1"] | None = None
    rich_content: RichDocument | None = None
    content_revision: str | None = None
    rich_mentions: list[RichMentionResponse] | None = None
