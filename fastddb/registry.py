"""Process-wide registry of Pydantic model → DynamoDB binding mappings.

The registry is the single source of truth for binding metadata. Every
runtime operation — Repository reads/writes, condition compilation,
transaction bookkeeping, key composition — resolves a model class to its
binding by consulting the registry.

Population
----------
The registry is populated at import time via the decorator API in
`fastddb.decorators` (`@fastddb.Object`, `@fastddb.Attribute`) or the
bound-handle factories (`fastddb.bind_object`, `fastddb.bind_attribute`).
Both routes call the same `register_*` methods internally.

A module-level default singleton (`registry`) is used by the public API.
Tests and multi-tenant applications can instantiate their own `Registry`
and pass it explicitly to decorators and repositories that accept a
`registry=` keyword argument.

Lifecycle
---------
Registration is expected to happen during application bootstrap. Once the
application has finished wiring up models, calling `Registry.lock()`
freezes the registry against further mutation so that late imports with
unregistered models fail loudly rather than silently.
"""

from __future__ import annotations

from typing import Iterator

from pydantic import BaseModel

from ._types import M
from .bindings import AttributeBinding, Binding, ObjectBinding
from .errors import DuplicateBindingError, MissingBindingError, RegistryLockedError


class Registry:
    """Holds the mapping between Pydantic models and their DynamoDB bindings.

    Instances are rarely created directly by end users; the module-level
    `registry` singleton is the default for the decorator API. Custom
    registries exist mainly to support test isolation (a fresh registry
    per test) and multi-tenant scenarios (different tenants with different
    binding sets).
    """

    def __init__(self) -> None:
        # Insertion-order-preserving map from Pydantic class to its binding.
        # Python dicts preserve insertion order, which is what `iter_all`
        # and `children_of` rely on for deterministic registration-order
        # traversal.
        self._bindings: dict[type[BaseModel], Binding] = {}
        self._locked: bool = False

    def register_object(self, binding: ObjectBinding[M]) -> None:
        """Insert an `ObjectBinding` into the registry.

        Raises:
            DuplicateBindingError: if `binding.model` is already registered.
            InvalidKeyTemplateError: if a template segment references an
                unknown field or uses an unsupported type.
            RegistryLockedError: if the registry has been locked.
        """
        if self._locked:
            raise RegistryLockedError(
                f"Cannot register {binding.model.__name__!r}: registry is locked."
            )
        if binding.model in self._bindings:
            raise DuplicateBindingError(
                f"{binding.model.__name__!r} is already registered."
            )
        self._bindings[binding.model] = binding

    def register_attribute(
        self,
        binding: AttributeBinding[M, BaseModel],
    ) -> None:
        """Insert an `AttributeBinding` into the registry.

        The parent declared by `binding.parent` must already be registered
        at the moment of this call — forward references are not supported.
        This constraint keeps the parent chain traversable immediately and
        catches import-order bugs at bind time.

        Raises:
            DuplicateBindingError: if `binding.model` is already registered.
            InvalidParentError: if `binding.parent` has no registered binding.
            InvalidKeyTemplateError: if a template segment references an
                unknown field.
            RegistryLockedError: if the registry has been locked.
        """
        from .errors import InvalidParentError

        if self._locked:
            raise RegistryLockedError(
                f"Cannot register {binding.model.__name__!r}: registry is locked."
            )
        if binding.model in self._bindings:
            raise DuplicateBindingError(
                f"{binding.model.__name__!r} is already registered."
            )
        if binding.parent not in self._bindings:
            raise InvalidParentError(
                f"Parent {binding.parent.__name__!r} is not registered. "
                f"Register the parent before its children."
            )
        self._bindings[binding.model] = binding

    # ------------------------------------------------------------------
    # Lookups
    # ------------------------------------------------------------------

    def get(self, model: type[M]) -> Binding:
        """Return the binding registered for `model`.

        Raises:
            MissingBindingError: if `model` has no binding.
        """
        if model not in self._bindings:
            raise MissingBindingError(f"{model.__name__!r} has no registered binding.")
        return self._bindings[model]

    def get_object(self, model: type[M]) -> ObjectBinding[M]:
        """Return an `ObjectBinding` for `model`, narrowed by type.

        Raises:
            MissingBindingError: if `model` has no binding.
            BindingError: if `model` is registered as an Attribute, not an Object.
        """
        from .errors import BindingError

        binding = self.get(model)
        if not isinstance(binding, ObjectBinding):
            raise BindingError(
                f"{model.__name__!r} is registered as an Attribute, not an Object."
            )
        return binding

    def get_attribute(
        self,
        model: type[M],
    ) -> AttributeBinding[M, BaseModel]:
        """Return an `AttributeBinding` for `model`, narrowed by type.

        Raises:
            MissingBindingError: if `model` has no binding.
            BindingError: if `model` is registered as an Object, not an Attribute.
        """
        from .errors import BindingError

        binding = self.get(model)
        if not isinstance(binding, AttributeBinding):
            raise BindingError(
                f"{model.__name__!r} is registered as an Object, not an Attribute."
            )
        return binding

    def parent_chain(self, model: type[BaseModel]) -> list[Binding]:
        """Walk the parent chain from the root Object down to `model`.

        Returns a list beginning with the root `ObjectBinding` and ending
        with `model`'s own binding. For a root Object the returned list
        has a single element. Used by key composition to concatenate SK
        templates in order.

        Raises:
            MissingBindingError: if `model` has no binding.
        """
        chain: list[Binding] = []
        current: type[BaseModel] = model
        while True:
            binding = self.get(current)
            chain.append(binding)
            if isinstance(binding, ObjectBinding):
                break
            current = binding.parent  # type: ignore[union-attr]
        chain.reverse()
        return chain

    def children_of(
        self,
        parent: type[BaseModel],
    ) -> list[AttributeBinding[BaseModel, BaseModel]]:
        """Return every `AttributeBinding` whose immediate parent is `parent`.

        Used by `Repository.load()` to know which child types to
        deserialise from a partition Query's results. The list is ordered
        by registration time for determinism.
        """
        return [
            b
            for b in self._bindings.values()
            if isinstance(b, AttributeBinding) and b.parent is parent
        ]

    def iter_all(self) -> Iterator[Binding]:
        """Iterate over every registered binding in registration order."""
        yield from self._bindings.values()

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def lock(self) -> None:
        """Freeze the registry against further mutation.

        After `lock()`, any subsequent `register_object` or
        `register_attribute` call raises `RegistryLockedError`. Intended
        for production entry points to catch late-import registrations
        that would otherwise silently succeed.
        """
        self._locked = True

    @property
    def locked(self) -> bool:
        """Whether the registry is currently locked against mutation."""
        return self._locked


registry: Registry = Registry()
"""Module-level default registry, used by the public decorator API.

Applications that need isolation (tests, multi-tenant services) should
construct their own `Registry` instance and pass it explicitly rather
than relying on this singleton.
"""
