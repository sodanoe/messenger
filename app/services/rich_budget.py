"""Conservative full-document budgets; the persisted format cannot be downgraded."""
from collections.abc import Callable, Iterable, Sequence
from typing import TypeVar

# Charge the maximum allowed rich ciphertext AND projection per document,
# regardless of its current size. Together with bounded mention metadata,
# this also bounds a racing style/content edit between two authorized reads.
MAX_FULL_RICH_DOCUMENTS = 8
MAX_PENDING_RICH_FRAMES = 8

T = TypeVar("T")


def rich_prefix(items: Sequence[T], rich_ids: set[int], ids_for: Callable[[T], Iterable[int]]) -> list[T]:
    """Take an ordered prefix of atomic records (e.g. a root + last reply)."""
    selected: list[T] = []
    charged: set[int] = set()
    for item in items:
        new = set(ids_for(item)) & rich_ids
        if selected and len(charged | new) > MAX_FULL_RICH_DOCUMENTS:
            break
        selected.append(item)
        charged.update(new)
    return selected
