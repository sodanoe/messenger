"""Rich visible-text semantics, independent of legacy Markdown interpretation."""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from app.schemas.rich import (
    MAX_MENTION_OCCURRENCES, RichCodeBlock, RichDocument, RichImageBlock, RichParagraph, RichRun,
)


# Only the URL portion of Markdown's IGNORE grammar, not Markdown itself.
# A literal backtick/asterisk/bracket is visible rich text, not markup.
_URL = re.compile(
    r'(?:\b[a-z][a-z0-9+.-]{0,30}://|\bwww\.|\bmailto:|//)[^\s<>"`]+',
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class RichMentionOccurrence:
    block: int
    item: int | None
    start: int
    end: int
    username: str
    group: str | None = None


@dataclass(frozen=True, slots=True)
class RichMentionScan:
    personal: frozenset[str]
    groups: frozenset[str]
    occurrences: tuple[RichMentionOccurrence, ...]


def _visible_runs(runs: list[RichRun]) -> tuple[str, list[tuple[int, int]]]:
    text_parts = []
    excluded = []
    offset = 0
    for run in runs:
        end = offset + len(run.text)
        if any(mark.type in ("link", "code") for mark in run.marks):
            excluded.append((offset, end))
        text_parts.append(run.text)
        offset = end
    return "".join(text_parts), excluded


def _merged_ranges(ranges: list[tuple[int, int]]) -> list[tuple[int, int]]:
    merged: list[tuple[int, int]] = []
    for start, end in sorted(ranges):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
        else:
            merged.append((start, end))
    return merged


def _visual_continuation(char: str) -> bool:
    category = unicodedata.category(char)
    return category == "Cf" or category.startswith("M")


def _text_chunks(document: RichDocument):
    for block_index, block in enumerate(document.blocks):
        if isinstance(block, (RichCodeBlock, RichImageBlock)):
            continue
        if isinstance(block, RichParagraph):
            yield block_index, None, block.runs
        else:
            for item_index, item in enumerate(block.items):
                yield block_index, item_index, item.runs


def scan_rich_mentions(document: RichDocument, *, group_chat: bool) -> RichMentionScan:
    """Match exact visible tokens across run styles, never create partial pings."""
    from app.repositories.chat.mention_repo import GROUP_NAMES, GROUP_TOKEN, MENTION

    personal, groups, occurrences = set(), set(), []
    for block_index, item_index, runs in _text_chunks(document):
        text, excluded = _visible_runs(runs)
        if "@" not in text:
            continue
        excluded.extend(match.span() for match in _URL.finditer(text))
        ranges = _merged_ranges(excluded)
        cursor = 0
        # UNMASKED whole text. Masking '_' in a code/link run could turn
        # visible @user_name into a spurious @user match.
        for match in MENTION.finditer(text):
            start, end = match.span()
            while cursor < len(ranges) and ranges[cursor][1] <= start:
                cursor += 1
            if cursor < len(ranges) and ranges[cursor][0] < end:
                continue
            if match[2] is not None:
                if ((start > 0 and _visual_continuation(text[start - 1]))
                        or (end < len(text) and _visual_continuation(text[end]))):
                    continue
            name = match[1] or match[2]
            if group_chat and match[2] in GROUP_NAMES:
                if GROUP_TOKEN.match(text, start):
                    groups.add(name)
                    occurrences.append(RichMentionOccurrence(block_index, item_index, start, end, name, name))
            else:
                personal.add(name)
                occurrences.append(RichMentionOccurrence(block_index, item_index, start, end, name))
            if len(occurrences) > MAX_MENTION_OCCURRENCES:
                raise ValueError("Too many rich mention occurrences")
    return RichMentionScan(frozenset(personal), frozenset(groups), tuple(occurrences))


def rich_trigger_token(document: RichDocument) -> str:
    """Only the first visible token of a normal paragraph may trigger a hook."""
    # Skip empty blocks, but the first visible token must belong to a
    # paragraph, not a list or code example whose projection lost markers.
    for block in document.blocks:
        if isinstance(block, RichImageBlock):
            # The image is visible content, but its metadata is not a trigger.
            return ""
        if isinstance(block, RichCodeBlock):
            if block.text.strip():
                return ""
            continue
        if not isinstance(block, RichParagraph):
            if any(run.text.strip() for item in block.items for run in item.runs):
                return ""
            continue
        text, excluded = _visible_runs(block.runs)
        token = re.search(r"\S+", text)
        if not token:
            continue
        start, end = token.span()
        if any(left < end and right > start for left, right in excluded):
            return ""
        return token[0]
    return ""


def resolved_rich_mentions(document: RichDocument, mentions: list[dict], group: str | None, *, group_chat: bool) -> list[dict]:
    """Only paint occurrences whose identity is in authoritative stored metadata."""
    resolved = {mention["username"]: mention["user_id"] for mention in mentions}
    scan = scan_rich_mentions(document, group_chat=group_chat)
    result = []
    for occurrence in scan.occurrences:
        base = {
            "block": occurrence.block, "item": occurrence.item, "start": occurrence.start,
            "end": occurrence.end, "username": occurrence.username,
        }
        if occurrence.group is not None:
            if group == occurrence.group:
                result.append({**base, "kind": "group", "group": group})
        elif occurrence.username in resolved:
            result.append({**base, "kind": "user", "user_id": resolved[occurrence.username]})
    return result
