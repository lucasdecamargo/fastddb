"""Sentinel keywords that FastDDB resolves at key-composition time.

The `Meta` namespace holds pre-defined tokens usable as segments in `pk=[...]`
and `sk=[...]` templates. At put/query time the framework substitutes each
token with a value derived from the binding or the model instance.

The namespace is intentionally extensible: new sentinels may be added in
future versions without breaking existing bindings. See individual enum
members for current semantics.
"""

from __future__ import annotations

from enum import Enum
from typing import Union


class Meta(Enum):
    """Enumerated sentinel tokens usable inside PK/SK templates.

    Example:
        @fastddb.Object(
            table="pets",
            pk=["dog_id"],
            sk=[Meta.OBJECT_CLASS],
        )
        class Dog(BaseModel):
            dog_id: str

    When FastDDB composes Dog's sort key it replaces `Meta.OBJECT_CLASS` with
    the configured `object_class` string (default: the class `__name__`).
    """

    OBJECT_CLASS = "__object_class__"
    """Replaced by the ObjectClass name of the bound model.

    Resolves to the `object_class=` argument passed at bind time, or — if
    omitted — to the Pydantic class `__name__`. Authors are encouraged to
    pass an explicit `object_class` so that key schemes remain stable across
    class renames.
    """


KeySegment = Union[str, Meta]
"""A single segment of a PK/SK template.

- A `str` names a field on the bound Pydantic model whose current value will
  be read and stringified at put time.
- A `Meta` member is a framework-resolved sentinel (see `Meta` for the list).

Segment order is preserved in the composed key; the binding's configured
formatter decides how segments are joined and whether any prefix/suffix is
applied.
"""
