"""The labels a campaign can carry, saying what kind of game it is.

A closed set, so the app can translate them and filter by them. A campaign has
any number of them, or none; they describe it and change nothing about it.
"""
from typing import Any, Iterable

#: Every label, in the order they are shown.
LABELS = (
    "online",
    "in_person",
    "play_by_post",
    "west_marches",
    "multi_gm",
    "gm_less",
    "solo",
)


def clean_labels(labels: Iterable[str]) -> list[str]:
    """``labels`` once each and in order. Raises ValueError for an unknown one."""
    wanted = set(labels)
    unknown = sorted(wanted - set(LABELS))
    if unknown:
        raise ValueError(f"Unknown campaign label: {unknown[0]!r} (expected: {', '.join(LABELS)})")
    return [label for label in LABELS if label in wanted]


def known_labels(stored: Any) -> list[str]:
    """A stored list, without any label this version does not have."""
    return [label for label in LABELS if label in stored] if isinstance(stored, list) else []
