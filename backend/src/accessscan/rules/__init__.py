"""The rule set.

Importing this package registers every rule. Rule modules are imported for their
side effect of calling `@rule`, which is why they are re-exported rather than unused.
"""

from accessscan.rules import (
    buttons,
    document,
    embeds,
    forms,
    headings,
    images,
    links,
    tables,
    viewport,
)
from accessscan.rules.registry import REGISTRY, RuleFn, rule

__all__ = [
    "REGISTRY",
    "RuleFn",
    "buttons",
    "document",
    "embeds",
    "forms",
    "headings",
    "images",
    "links",
    "rule",
    "tables",
    "viewport",
]
