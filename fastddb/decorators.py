"""Public registration API: decorators and bound-handle factories.

FastDDB supports two equivalent registration styles that write to the same
underlying `Registry`. The choice is purely ergonomic.

1. **Decorator form** — applied directly to a Pydantic class definition or
   called as a function on an existing class. Registers the binding and
   returns the class unchanged. The class itself is not mutated; no new
   type is introduced. All operations go through the `Repository`, which
   looks up bindings by class.

   ```python
   @fastddb.Object(
       table="pets",
       pk=["dog_id"],
       sk=[fastddb.Meta.OBJECT_CLASS],
   )
   class Dog(BaseModel):
       dog_id: str
       name: str
   ```

2. **Bound-handle factory form** — returns a `BoundObject` or
   `BoundAttribute` handle that carries the binding explicitly. The handle
   exposes the binding metadata for callers that prefer a separately
   named symbol (for example, when the Pydantic class is shared with code
   that should not know about DynamoDB at all).

   ```python
   DdbDog = fastddb.bind_object(
       Dog,
       table="pets",
       pk=["dog_id"],
       sk=[fastddb.Meta.OBJECT_CLASS],
   )
   ```

Both forms write the same `ObjectBinding` / `AttributeBinding` into the
registry. A given Pydantic class may be registered through one form only;
a second registration (via either form) raises `DuplicateBindingError`.
"""

from __future__ import annotations

from typing import Any, Callable, Generic, Mapping, Sequence, overload

from pydantic import BaseModel

from ._types import ChildT, M, ParentT
from .bindings import AttributeBinding, GSIBinding, ObjectBinding
from .keys import KeyFormatter
from .meta import KeySegment
from .registry import Registry, registry as default_registry


# ---------------------------------------------------------------------------
# Decorator / registration form — Object
# ---------------------------------------------------------------------------


@overload
def Object(
    model: type[M],
    /,
    *,
    table: str,
    pk: Sequence[KeySegment],
    sk: Sequence[KeySegment],
    object_class: str | None = None,
    gsi: Mapping[str, GSIBinding] | None = None,
    pk_formatter: KeyFormatter | None = None,
    sk_formatter: KeyFormatter | None = None,
    registry: Registry | None = None,
) -> type[M]: ...


@overload
def Object(
    *,
    table: str,
    pk: Sequence[KeySegment],
    sk: Sequence[KeySegment],
    object_class: str | None = None,
    gsi: Mapping[str, GSIBinding] | None = None,
    pk_formatter: KeyFormatter | None = None,
    sk_formatter: KeyFormatter | None = None,
    registry: Registry | None = None,
) -> Callable[[type[M]], type[M]]: ...


def Object(model=None, /, **kwargs):  # type: ignore[no-untyped-def]
    """Register a Pydantic class as a root DynamoDB Object.

    Usable as a class decorator (without `model`) or as a function call
    (with `model` as the first positional argument). In either form the
    registry receives an `ObjectBinding` and the original class is
    returned unchanged — no mutation, no new type.

    Args:
        model: The Pydantic class being registered. Omit when using as a
            decorator; the decorated class is injected automatically.
        table: Physical DynamoDB table name.
        pk: Ordered PK template segments. Each segment is either a field
            name on `model` (string) or a `Meta` sentinel. Inherited by
            every Attribute under this Object.
        sk: Ordered SK template segments.
        object_class: Class tag substituted for `Meta.OBJECT_CLASS` in
            this Object's and its descendants' templates. Defaults to
            `model.__name__` when omitted; pass an explicit value to
            keep data stable across class renames.
        gsi: Mapping from logical GSI name to `GSIBinding`. The physical
            indexes must already exist in DynamoDB.
        pk_formatter: Per-binding override of the PK formatter. Falls
            back to the process-wide default when `None`.
        sk_formatter: Per-binding override of the SK formatter.
        registry: Target registry. Defaults to the process-wide singleton.

    Raises:
        DuplicateBindingError: if `model` is already registered.
        InvalidKeyTemplateError: if the template references unknown fields.
        RegistryLockedError: if the target registry has been locked.
    """
    ...


# ---------------------------------------------------------------------------
# Decorator / registration form — Attribute
# ---------------------------------------------------------------------------


@overload
def Attribute(
    model: type[ChildT],
    /,
    *,
    parent: type[ParentT],
    sk: Sequence[KeySegment],
    object_class: str | None = None,
    entity_class: type[BaseModel] | None = None,
    skip_parent_check: bool = False,
    registry: Registry | None = None,
) -> type[ChildT]: ...


@overload
def Attribute(
    *,
    parent: type[ParentT],
    sk: Sequence[KeySegment],
    object_class: str | None = None,
    entity_class: type[BaseModel] | None = None,
    skip_parent_check: bool = False,
    registry: Registry | None = None,
) -> Callable[[type[ChildT]], type[ChildT]]: ...


def Attribute(model=None, /, **kwargs):  # type: ignore[no-untyped-def]
    """Register a Pydantic class as a child Attribute of a parent Object.

    Usable as a decorator or a function call. The Attribute inherits the
    parent's PK template and extends the parent SK chain with its own
    segments.

    Args:
        model: The Pydantic class being registered.
        parent: The parent class — must itself be a registered Object or
            Attribute (Attributes may nest arbitrarily deep).
        sk: The Attribute's own SK template segments.
        object_class: Class tag for `Meta.OBJECT_CLASS` in this
            Attribute's own segments. Defaults to `model.__name__`.
        entity_class: Target class for foreign-key resolution. When set,
            the Attribute is treated as a link to an entity in another
            partition and can be expanded via `Repository.resolve()`.
        skip_parent_check: When True, writes to this Attribute skip the
            parent-exists `ConditionCheck` that would otherwise be
            enforced. Default is False — parent existence is always
            enforced, at the cost of one extra WCU per write.
        registry: Target registry. Defaults to the process-wide singleton.

    Raises:
        DuplicateBindingError: if `model` is already registered.
        InvalidParentError: if `parent` has no registered binding.
        InvalidKeyTemplateError: if the template references unknown fields.
        RegistryLockedError: if the target registry has been locked.
    """
    ...


# ---------------------------------------------------------------------------
# Bound-handle factory form
# ---------------------------------------------------------------------------


class BoundObject(Generic[M]):
    """Explicit handle for a registered root Object.

    Returned by `bind_object`. Holds a reference to the Pydantic class and
    its `ObjectBinding`. The handle is passive — it does not expose
    operations itself; callers use a `Repository` for actual DDB work.
    Its purpose is to give applications a separately named symbol for the
    bound class, which some codebases prefer over implicit registry lookups.

    Attributes:
        model: The underlying Pydantic class.
        binding: The `ObjectBinding` registered for `model`.
    """

    model: type[M]
    binding: ObjectBinding[M]

    def __init__(self, binding: ObjectBinding[M]) -> None:
        self.binding = binding
        self.model = binding.model


class BoundAttribute(Generic[ChildT, ParentT]):
    """Explicit handle for a registered child Attribute.

    Returned by `bind_attribute`. See `BoundObject` for the rationale.

    Attributes:
        model: The underlying Pydantic class.
        binding: The `AttributeBinding` registered for `model`.
    """

    model: type[ChildT]
    binding: AttributeBinding[ChildT, ParentT]

    def __init__(self, binding: AttributeBinding[ChildT, ParentT]) -> None:
        self.binding = binding
        self.model = binding.model


def bind_object(
    model: type[M],
    /,
    *,
    table: str,
    pk: Sequence[KeySegment],
    sk: Sequence[KeySegment],
    object_class: str | None = None,
    gsi: Mapping[str, GSIBinding] | None = None,
    pk_formatter: KeyFormatter | None = None,
    sk_formatter: KeyFormatter | None = None,
    registry: Registry | None = None,
) -> BoundObject[M]:
    """Register `model` as an Object and return a `BoundObject` handle.

    Semantically identical to calling `Object(model, ...)` except that the
    return value is a typed handle instead of the raw class. Use this form
    when you prefer a separately named symbol (e.g.
    ``DdbDog = bind_object(Dog, ...)``) over the implicit registry lookup.
    """
    binding: ObjectBinding[M] = ObjectBinding(
        model=model,
        table=table,
        pk=tuple(pk),
        sk=tuple(sk),
        object_class=object_class if object_class is not None else model.__name__,
        gsi=dict(gsi) if gsi is not None else {},
        pk_formatter=pk_formatter,
        sk_formatter=sk_formatter,
    )
    target = registry if registry is not None else default_registry
    target.register_object(binding)
    return BoundObject(binding)


def bind_attribute(
    model: type[ChildT],
    /,
    *,
    parent: type[ParentT],
    sk: Sequence[KeySegment],
    object_class: str | None = None,
    entity_class: type[BaseModel] | None = None,
    skip_parent_check: bool = False,
    registry: Registry | None = None,
) -> BoundAttribute[ChildT, ParentT]:
    """Register `model` as an Attribute of `parent` and return a `BoundAttribute`.

    Semantically identical to calling `Attribute(model, parent=parent, ...)`
    except that the return value is a typed handle instead of the raw class.
    """
    binding: AttributeBinding[ChildT, ParentT] = AttributeBinding(
        model=model,
        parent=parent,
        sk=tuple(sk),
        object_class=object_class if object_class is not None else model.__name__,
        entity_class=entity_class,
        skip_parent_check=skip_parent_check,
    )
    target = registry if registry is not None else default_registry
    target.register_attribute(binding)
    return BoundAttribute(binding)
