"""Immutable binding specifications for Objects, Attributes, and GSIs.

A *binding* is the bridge between a Pydantic model class and its physical
DynamoDB representation: which table it lives in, how its PK and SK are
composed from its fields, how it relates to its parent (if any), and which
secondary indexes are available for querying it.

Bindings are stored in the `Registry` keyed by Pydantic class. Each model
holds at most one binding, either an `ObjectBinding` (for root entities that
own a partition) or an `AttributeBinding` (for child entities that share a
parent's partition).

Bindings are frozen dataclasses — they are constructed once at registration
time and never mutated afterwards. Runtime code that needs binding metadata
asks the registry rather than carrying mutable references around.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Generic, Literal, Mapping, Sequence, Union

from pydantic import BaseModel

from ._types import ChildT, M, ParentT
from .keys import KeyFormatter
from .meta import KeySegment


# ---------------------------------------------------------------------------
# GSI
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class GSIBinding:
    """Specification of a Global Secondary Index on a bound Object.

    Declared at bind time via the `gsi=` argument on `@fastddb.Object`. The
    physical index must already exist in DynamoDB; FastDDB does not manage
    table or index provisioning.

    Attributes:
        name: Physical index name, exactly as declared in DynamoDB.
        pk: Template segments composing the GSI's partition-key value.
            Same grammar as the primary `pk` template: field names and
            `Meta` sentinels.
        sk: Optional template segments for the GSI's sort key. `None` for
            hash-only GSIs.
        projection: Which non-key attributes the GSI projects.
            - ``"ALL"`` — project every attribute (most flexible, most cost).
            - ``"KEYS_ONLY"`` — project only the base PK/SK (cheapest).
            - a list of field names — project only those fields.
    """

    name: str
    pk: Sequence[KeySegment]
    sk: Sequence[KeySegment] | None = None
    projection: Union[Literal["ALL", "KEYS_ONLY"], Sequence[str]] = "ALL"


# ---------------------------------------------------------------------------
# Object
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ObjectBinding(Generic[M]):
    """Binding metadata for a root Pydantic model persisted as a DynamoDB Object.

    An Object owns a partition. Its PK template is composed from its own
    fields; its SK template typically contains `Meta.OBJECT_CLASS` so that a
    partition `Query` can distinguish the root item from its children by SK
    prefix.

    Attributes:
        model: The Pydantic class this binding describes.
        table: Physical DynamoDB table name. Must exist before the binding
            is used at runtime.
        pk: Ordered PK template segments. Inherited verbatim by every
            child Attribute under this Object.
        sk: Ordered SK template segments. The Object's own SK is the base
            from which descendant Attributes extend their prefixes.
        object_class: Class tag substituted wherever `Meta.OBJECT_CLASS`
            appears in this Object's or its children's templates. Defaults
            to `model.__name__` at registration time; pass an explicit
            value to insulate the data model from class renames.
        gsi: Mapping from logical GSI name to `GSIBinding`. Empty when the
            Object has no secondary indexes declared.
        pk_formatter: Optional per-binding override of the PK formatter.
            Falls back to the process-wide default when `None`.
        sk_formatter: Optional per-binding override of the SK formatter.
    """

    model: type[M]
    table: str
    pk: Sequence[KeySegment]
    sk: Sequence[KeySegment]
    object_class: str
    gsi: Mapping[str, GSIBinding] = field(default_factory=dict)
    pk_formatter: KeyFormatter | None = None
    sk_formatter: KeyFormatter | None = None


# ---------------------------------------------------------------------------
# Attribute
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class AttributeBinding(Generic[ChildT, ParentT]):
    """Binding metadata for a Pydantic model persisted as a child Attribute.

    An Attribute shares the PK template of its parent (inherited verbatim)
    and extends the parent's SK chain with its own segments. The effective
    SK of an Attribute is the concatenation of every ancestor SK template
    plus the Attribute's own, producing the nested prefix scheme that lets
    a single `Query` return a root and all its descendants:

        Dog                 sk=[OBJECT_CLASS]              -> "Dog#"
        DogAppointment      sk=[OBJECT_CLASS, "date"]      -> "Dog#DogAppointment#<date>#"
        DogAppointmentNote  sk=[OBJECT_CLASS]              -> "Dog#DogAppointment#<date>#DogAppointmentNote#"

    Attributes:
        model: The Pydantic class this binding describes.
        parent: The parent class. Must itself be a registered Object or
            Attribute. Nested attributes are supported recursively.
        sk: The Attribute's own SK template segments. Appended to the
            parent chain by `resolve_sk`.
        object_class: Class tag for this Attribute; substituted wherever
            `Meta.OBJECT_CLASS` appears in this Attribute's own segments.
            Defaults to `model.__name__`.
        entity_class: Optional target class for foreign-key resolution.
            When set, the Attribute is treated as a link to an entity that
            lives in a different partition and can be expanded via
            `Repository.resolve()`. Unset for ordinary co-located children.
        skip_parent_check: When True, writes to this Attribute skip the
            parent-exists `ConditionCheck` that would otherwise be inserted
            automatically. Saves one WCU per write at the cost of
            referential integrity. Defaults to False (parent is enforced).
    """

    model: type[ChildT]
    parent: type[BaseModel]
    sk: Sequence[KeySegment]
    object_class: str
    entity_class: type[BaseModel] | None = None
    skip_parent_check: bool = False


# ---------------------------------------------------------------------------
# Sum type
# ---------------------------------------------------------------------------


Binding = Union[ObjectBinding, AttributeBinding]
"""Sum type: either an Object or an Attribute binding.

A single Pydantic class has at most one binding of either kind. Registry
lookups return `Binding`; callers that need one specific variant should use
`Registry.get_object` or `Registry.get_attribute` to get type-narrowed access.
"""
