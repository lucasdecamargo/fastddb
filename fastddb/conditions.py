"""Typed condition expression builder.

FastDDB distinguishes two kinds of conditions based on what they can
reference:

1. **Same-item conditions** — reference only fields on the item currently
   being written. These translate to a DynamoDB `ConditionExpression` on a
   single `PutItem` / `UpdateItem` / `DeleteItem` call and are cheap
   (no extra RCU/WCU cost beyond the write itself).

   Example: `where(Dog).version == 3`

2. **Cross-item conditions** — reference the existence or state of a
   *different* item, possibly in another partition. DynamoDB cannot
   express these in a single-item operation, so FastDDB only accepts them
   inside a `Repository.transaction()` block where they compile to a
   `ConditionCheck` entry in `TransactWriteItems`.

   Example: `Exists(Dog, dog_id="dog-1")`

Using a cross-item condition with `Repository.update(obj, when=...)` is a
static error: the expression builder marks conditions with their scope
and the repository rejects mismatches at compile time, before any DDB
traffic is generated.
"""

from __future__ import annotations

from typing import Any, Generic, overload

from pydantic import BaseModel

from ._types import M


class Condition:
    """An opaque, composable condition expression.

    Instances are produced by the expression builder (`where`, `Exists`,
    `NotExists`) and combined with Python operators:

    - ``&`` — logical AND (`a & b`)
    - ``|`` — logical OR  (`a | b`)
    - ``~`` — logical NOT (`~a`)

    The underlying DynamoDB expression string, attribute-name map, and
    attribute-value map are built lazily at operation time, once the
    target call (single-item vs. transaction) is known.
    """

    def __and__(self, other: Condition) -> Condition: ...
    def __or__(self, other: Condition) -> Condition: ...
    def __invert__(self) -> Condition: ...


class FieldRef(Generic[M]):
    """Typed reference to a named field on a bound model.

    Returned by attribute access on the object produced by `where(Model)`.
    Supports the full set of DynamoDB condition operators; each operator
    returns a same-item `Condition` anchored at this field.

    Example:
        where(Dog).breed == "Dachshund"
        where(Dog).age > 5
        where(Dog).name.begins_with("R")
        where(Dog).tags.contains("friendly")
    """

    # Comparison operators (return same-item Conditions)
    def __eq__(self, other: Any) -> Condition: ...  # type: ignore[override]
    def __ne__(self, other: Any) -> Condition: ...  # type: ignore[override]
    def __lt__(self, other: Any) -> Condition: ...
    def __le__(self, other: Any) -> Condition: ...
    def __gt__(self, other: Any) -> Condition: ...
    def __ge__(self, other: Any) -> Condition: ...

    # DynamoDB-specific functions
    def begins_with(self, prefix: str) -> Condition:
        """Build a `begins_with(<field>, prefix)` condition. String fields only."""
        ...

    def contains(self, value: Any) -> Condition:
        """Build a `contains(<field>, value)` condition.

        Works on String (substring), Set (membership), and List (element)
        attributes.
        """
        ...

    def between(self, low: Any, high: Any) -> Condition:
        """Build a `<field> BETWEEN low AND high` condition (inclusive)."""
        ...

    def is_in(self, values: list[Any]) -> Condition:
        """Build a `<field> IN (v1, v2, ...)` condition.

        DynamoDB limits the `IN` list to 100 values; this method raises
        `InvalidKeyTemplateError` when the limit is exceeded.
        """
        ...

    def exists(self) -> Condition:
        """Build an `attribute_exists(<field>)` condition."""
        ...

    def not_exists(self) -> Condition:
        """Build an `attribute_not_exists(<field>)` condition."""
        ...


class _WhereProxy(Generic[M]):
    """Internal helper returned by `where(Model)`.

    Attribute access on this proxy returns a `FieldRef` bound to the
    requested field. Access to a name that is not a valid field on
    `Model` raises `AttributeError` (and is caught statically by type
    checkers that know `Model`).
    """

    def __getattr__(self, name: str) -> FieldRef[M]: ...


def where(model: type[M]) -> _WhereProxy[M]:
    """Entry point for building same-item conditions.

    Returns a proxy whose attribute access yields `FieldRef` instances
    typed to `model`. Every condition produced from the returned proxy
    is tagged as same-item scope, so passing it to
    `Repository.update(obj, when=...)` is valid, but passing it to a
    cross-item context (`ensure` inside a transaction that targets a
    different item) is a static error.
    """
    ...


# ---------------------------------------------------------------------------
# Cross-item conditions
# ---------------------------------------------------------------------------


@overload
def Exists(instance: BaseModel, /) -> Condition: ...


@overload
def Exists(model: type[M], /, **keys: Any) -> Condition: ...


def Exists(model_or_instance, /, **keys):  # type: ignore[no-untyped-def]
    """Build a cross-item existence condition.

    Two calling forms:

    1. **By instance** — the target item is the one the instance
       represents, identified by the instance's PK/SK as composed by its
       binding:

           Exists(rocky)

    2. **By class + keys** — the target is identified by supplying the
       key-contributing fields as keyword arguments:

           Exists(Dog, dog_id="dog-1")

    The returned `Condition` carries cross-item scope and is only valid
    inside a `Repository.transaction()` block, where it compiles to a
    `ConditionCheck` entry in `TransactWriteItems`. Using it with a
    single-item operation raises `BindingError` at compile time.
    """
    ...


@overload
def NotExists(instance: BaseModel, /) -> Condition: ...


@overload
def NotExists(model: type[M], /, **keys: Any) -> Condition: ...


def NotExists(model_or_instance, /, **keys):  # type: ignore[no-untyped-def]
    """Build a cross-item non-existence condition.

    Same calling conventions as `Exists`. See that function for details.
    """
    ...
