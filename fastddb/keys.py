"""Key template resolution and formatting.

Given a bound Pydantic instance, FastDDB composes physical `PK` and `SK`
string values by walking the instance's binding template, substituting each
segment, and passing the resulting ordered list to a `KeyFormatter`.

Segment substitution rules
--------------------------
- A string segment names a field on the bound model. Its value is read and
  stringified via Pydantic's `model_dump(mode="json")` semantics so that
  `datetime`, `UUID`, `Decimal` etc. produce stable, lexicographically
  sortable representations.
- A `Meta` sentinel is resolved against the binding metadata (e.g.
  `Meta.OBJECT_CLASS` → the binding's `object_class`).

SK inheritance
--------------
For a child `AttributeBinding`, SK composition walks the entire parent chain
from the root Object downward, concatenating each level's resolved SK
segments before the child's own. Example:

    Dog                sk=[OBJECT_CLASS]                 -> "Dog"
    DogAppointment     sk=[OBJECT_CLASS, "date"]         -> "Dog" + "DogAppointment" + "<date>"
    DogAppointmentNote sk=[OBJECT_CLASS]                 -> "Dog" + "DogAppointment" + "<date>" + "DogAppointmentNote"

The final string is produced by the binding's SK formatter, which the
default implementation joins with `#` and terminates with `#` to make
`begins_with` queries unambiguous.

Configurability
---------------
Default formatters live in this module. Applications may override them
globally with `configure_default_formatters(...)` or per-binding via the
`pk_formatter=` / `sk_formatter=` keyword arguments on `@fastddb.Object`.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Protocol, Sequence

from pydantic import BaseModel

from .meta import Meta

if TYPE_CHECKING:
    from .bindings import ObjectBinding


class KeyFormatter(Protocol):
    """Pluggable formatter invoked after template segments are resolved.

    A formatter receives the already-resolved segment strings and the
    ObjectClass name of the root entity, and returns the final key value
    that will be written to DynamoDB.

    Implementations must be pure functions: given the same inputs they
    must produce the same output. The framework caches formatter results
    for repeated puts of the same logical key.
    """

    def __call__(
        self,
        segments: Sequence[str],
        object_class: str,
    ) -> str: ...


def default_pk_formatter(
    segments: Sequence[str],
    object_class: str,
) -> str:
    """Default partition-key formatter.

    Format: ``"{object_class}#{seg1}#{seg2}#...#"``

    The ObjectClass is prepended by default so that two Objects sharing the
    same id namespace (e.g. a `Dog` and a `Cat` both identified by the
    string ``"1"``) land in different partitions.

    The trailing ``#`` is redundant for the PK itself (the PK is queried
    by equality, not `begins_with`) but is kept for symmetry with the SK
    formatter and to make raw DynamoDB items self-describing when inspected
    in the AWS console.

    Override via `configure_default_formatters` or per-binding.
    """
    return "#".join((object_class, *segments)) + "#"


def default_sk_formatter(
    segments: Sequence[str],
    object_class: str,
) -> str:
    """Default sort-key formatter.

    Format: ``"{seg1}#{seg2}#...#"``

    Segments are joined with ``#`` and a trailing ``#`` is appended. The
    trailing delimiter is load-bearing: it allows `begins_with("Dog#")` to
    match ``"Dog#..."`` items without accidentally matching ``"DogBreed#..."``.

    The root ObjectClass is not prepended here because SK segments already
    encode the class hierarchy via `Meta.OBJECT_CLASS` sentinels.
    """
    return "#".join(segments) + "#"


def configure_default_formatters(
    *,
    pk: KeyFormatter | None = None,
    sk: KeyFormatter | None = None,
) -> None:
    """Override the process-wide default PK/SK formatters.

    Per-binding overrides (set via `pk_formatter=` / `sk_formatter=` on
    `@fastddb.Object`) still take precedence. This call only changes the
    fallback applied when no per-binding override is provided.

    Must be invoked before any model is registered. Calling after the
    registry has received its first binding raises `BindingError`.

    Args:
        pk: Replacement PK formatter, or None to leave unchanged.
        sk: Replacement SK formatter, or None to leave unchanged.
    """
    ...


# ---------------------------------------------------------------------------
# Runtime resolution helpers
# ---------------------------------------------------------------------------


def resolve_pk(instance: BaseModel) -> str:
    """Compose the physical PK value for a bound model instance.

    Looks up the instance's binding, walks its PK template, reads source
    field values via Pydantic's JSON-mode serialisation, substitutes any
    `Meta` sentinels, and invokes the binding's PK formatter.

    For child Attributes, the PK template is inherited verbatim from the
    root Object — the child does not contribute its own PK segments.

    Raises:
        MissingBindingError: if `instance`'s class has no binding.
        InvalidKeyTemplateError: if a template field is missing or None.
        KeyLengthError: if the composed PK exceeds 2048 bytes.
        KeyCollisionError: if a value contains the delimiter character.
    """
    from .errors import (InvalidKeyTemplateError, KeyCollisionError,
                         KeyLengthError, MissingBindingError)
    from .registry import registry

    binding = registry.get_object(type(instance))
    if binding is None:
        raise MissingBindingError(
            f"{type(instance).__name__!r} has no registered binding."
        )

    # Resolve PK segments from the binding's PK template
    segments: list[str] = []
    for segment in binding.pk:
        if segment == Meta.OBJECT_CLASS:
            # Meta.OBJECT_CLASS is not used in PK values per the design
            # The formatter adds object_class as prefix
            continue
        elif isinstance(segment, str):
            # It's a field name - get the value from the instance
            if not hasattr(instance, segment):
                raise InvalidKeyTemplateError(
                    f"Field {segment!r} not found on {type(instance).__name__}."
                )
            value = getattr(instance, segment)
            if value is None:
                raise InvalidKeyTemplateError(
                    f"Field {segment!r} is None on {type(instance).__name__}."
                )
            str_value = str(value)
            # Check for delimiter collision
            if "#" in str_value:
                raise KeyCollisionError(
                    f"Field {segment!r} value contains '#': {str_value}"
                )
            segments.append(str_value)
        else:
            raise InvalidKeyTemplateError(f"Unsupported segment type: {segment!r}")

    # Use the binding's formatter or fall back to default
    formatter = (
        binding.pk_formatter
        if binding.pk_formatter is not None
        else default_pk_formatter
    )
    pk_value = formatter(segments, binding.object_class)

    # Check length limit (DynamoDB PK limit is 2048 bytes)
    if len(pk_value.encode("utf-8")) > 2048:
        raise KeyLengthError(f"Composed PK exceeds 2048 bytes: {pk_value[:50]}...")

    return pk_value


def resolve_sk(instance: BaseModel) -> str:
    """Compose the physical SK value for a bound model instance.

    Walks the full parent chain from the root Object down to `instance`,
    concatenating each level's resolved SK segments, and passes the result
    to the binding's SK formatter.

    Raises:
        MissingBindingError: if `instance`'s class has no binding.
        InvalidKeyTemplateError: if a template field is missing or None.
        KeyLengthError: if the composed SK exceeds 1024 bytes.
        KeyCollisionError: if a value contains the delimiter character.
    """
    from .errors import (InvalidKeyTemplateError, KeyCollisionError,
                         KeyLengthError, MissingBindingError)
    from .registry import registry

    binding = registry.get_object(type(instance))
    if binding is None:
        raise MissingBindingError(
            f"{type(instance).__name__!r} has no registered binding."
        )

    # Resolve SK segments from the binding's SK template
    segments: list[str] = []
    for segment in binding.sk:
        if segment == Meta.OBJECT_CLASS:
            segments.append(binding.object_class)
        elif isinstance(segment, str):
            # It's a field name - get the value from the instance
            if not hasattr(instance, segment):
                raise InvalidKeyTemplateError(
                    f"Field {segment!r} not found on {type(instance).__name__}."
                )
            value = getattr(instance, segment)
            if value is None:
                raise InvalidKeyTemplateError(
                    f"Field {segment!r} is None on {type(instance).__name__}."
                )
            str_value = str(value)
            # Check for delimiter collision
            if "#" in str_value:
                raise KeyCollisionError(
                    f"Field {segment!r} value contains '#': {str_value}"
                )
            segments.append(str_value)
        else:
            raise InvalidKeyTemplateError(f"Unsupported segment type: {segment!r}")

    # Use the binding's formatter or fall back to default
    formatter = (
        binding.sk_formatter
        if binding.sk_formatter is not None
        else default_sk_formatter
    )
    sk_value = formatter(segments, binding.object_class)

    # Check length limit (DynamoDB SK limit is 1024 bytes)
    if len(sk_value.encode("utf-8")) > 1024:
        raise KeyLengthError(f"Composed SK exceeds 1024 bytes: {sk_value[:50]}...")

    return sk_value


def resolve_pk_from_keys(model: type[BaseModel], /, **keys: Any) -> str:
    """Compose a PK value without materialising a full model instance.

    Useful for point lookups (`Repository.get(Dog, dog_id="x")`) where the
    caller supplies only the key-contributing fields as keyword arguments.
    Raises `InvalidKeyTemplateError` if any PK segment cannot be resolved
    from `keys`.
    """
    from .bindings import ObjectBinding
    from .errors import (InvalidKeyTemplateError, KeyCollisionError,
                         KeyLengthError)
    from .registry import registry

    # Walk up the parent chain to reach the root ObjectBinding (which owns the PK
    # template — child Attributes inherit the root's PK verbatim).
    current: type[BaseModel] = model
    while True:
        binding = registry.get(current)
        if isinstance(binding, ObjectBinding):
            obj_binding = binding
            break
        current = binding.parent  # type: ignore[union-attr]

    segments: list[str] = []
    for segment in obj_binding.pk:
        if segment == Meta.OBJECT_CLASS:
            # OBJECT_CLASS is not a value segment in the PK; the formatter prepends it.
            continue
        elif isinstance(segment, str):
            if segment not in keys or keys[segment] is None:
                raise InvalidKeyTemplateError(
                    f"PK field {segment!r} missing from supplied keys."
                )
            str_val = str(keys[segment])
            if "#" in str_val:
                raise KeyCollisionError(
                    f"PK field {segment!r} value contains '#': {str_val}"
                )
            segments.append(str_val)
        else:
            raise InvalidKeyTemplateError(f"Unsupported PK segment type: {segment!r}")

    formatter = (
        obj_binding.pk_formatter
        if obj_binding.pk_formatter is not None
        else default_pk_formatter
    )
    pk_value = formatter(segments, obj_binding.object_class)

    if len(pk_value.encode("utf-8")) > 2048:
        raise KeyLengthError(f"Composed PK exceeds 2048 bytes: {pk_value[:50]}...")

    return pk_value


def resolve_sk_prefix(model: type[BaseModel], /, **partial: Any) -> str:
    """Compose the longest SK prefix resolvable from a partial field set.

    Given a child class and a subset of its key-contributing fields, walk
    the parent SK chain + the child's own SK segments in order, stopping
    at the first segment whose value is not available in `partial`. The
    returned string is suitable for a DynamoDB `begins_with(SK, prefix)`
    filter and is the basis for `Repository.children()` and
    `Repository.query()` range reads.
    """
    from .bindings import AttributeBinding, ObjectBinding
    from .errors import KeyCollisionError
    from .registry import registry

    # Build the chain from root down to model (root first).
    chain = []
    current: type[BaseModel] = model
    while True:
        binding = registry.get(current)
        chain.append(binding)
        if isinstance(binding, ObjectBinding):
            break
        assert isinstance(binding, AttributeBinding)
        current = binding.parent
    chain.reverse()

    root_binding = chain[0]
    assert isinstance(root_binding, ObjectBinding)

    formatter = (
        root_binding.sk_formatter
        if root_binding.sk_formatter is not None
        else default_sk_formatter
    )

    segments: list[str] = []
    for level_binding in chain:
        stopped = False
        for segment in level_binding.sk:
            if segment == Meta.OBJECT_CLASS:
                segments.append(level_binding.object_class)
            elif isinstance(segment, str):
                if segment not in partial or partial[segment] is None:
                    stopped = True
                    break
                str_val = str(partial[segment])
                if "#" in str_val:
                    raise KeyCollisionError(
                        f"SK field {segment!r} value contains '#': {str_val}"
                    )
                segments.append(str_val)
            else:
                stopped = True
                break
        if stopped:
            break

    return formatter(segments, root_binding.object_class)
