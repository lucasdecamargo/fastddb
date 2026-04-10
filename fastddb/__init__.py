"""FastDDB — a Pydantic-based DynamoDB framework for Python.

Public entry point. Everything a user needs to bind Pydantic models to
DynamoDB and operate on them is re-exported here. A typical application
imports `fastddb` once and then uses the top-level names:

    import fastddb
    from pydantic import BaseModel

    @fastddb.Object(
        table="pets",
        pk=["dog_id"],
        sk=[fastddb.Meta.OBJECT_CLASS],
    )
    class Dog(BaseModel):
        dog_id: str
        name: str
        breed: str

    repo = fastddb.Repository(ddb_client)
    repo.put(Dog(dog_id="dog-1", name="Rocky", breed="Dachshund"))

The public surface is intentionally narrow — everything not re-exported
here is considered internal and subject to change without notice.
"""

from __future__ import annotations

from .bindings import (
    AttributeBinding,
    Binding,
    GSIBinding,
    ObjectBinding,
)
from .conditions import (
    Condition,
    Exists,
    FieldRef,
    NotExists,
    where,
)
from .decorators import (
    Attribute,
    BoundAttribute,
    BoundObject,
    Object,
    bind_attribute,
    bind_object,
)
from .errors import (
    BindingError,
    ConditionFailedError,
    DuplicateBindingError,
    FastDDBError,
    ImmutableKeyFieldError,
    InvalidKeyTemplateError,
    InvalidParentError,
    ItemAlreadyExistsError,
    ItemNotFoundError,
    KeyCollisionError,
    KeyLengthError,
    MissingBindingError,
    OperationError,
    ParentNotFoundError,
    RegistryLockedError,
    TransactionFailedError,
)
from .keys import (
    KeyFormatter,
    configure_default_formatters,
    default_pk_formatter,
    default_sk_formatter,
    resolve_pk,
    resolve_pk_from_keys,
    resolve_sk,
    resolve_sk_prefix,
)
from .meta import KeySegment, Meta
from .registry import Registry, registry
from .repository import Repository
from .transaction import TransactionContext

__all__ = [
    # Bindings (data classes)
    "AttributeBinding",
    "Binding",
    "GSIBinding",
    "ObjectBinding",
    # Conditions
    "Condition",
    "Exists",
    "FieldRef",
    "NotExists",
    "where",
    # Decorators & bound-handle factories
    "Attribute",
    "BoundAttribute",
    "BoundObject",
    "Object",
    "bind_attribute",
    "bind_object",
    # Errors
    "BindingError",
    "ConditionFailedError",
    "DuplicateBindingError",
    "FastDDBError",
    "ImmutableKeyFieldError",
    "InvalidKeyTemplateError",
    "InvalidParentError",
    "ItemAlreadyExistsError",
    "ItemNotFoundError",
    "KeyCollisionError",
    "KeyLengthError",
    "MissingBindingError",
    "OperationError",
    "ParentNotFoundError",
    "RegistryLockedError",
    "TransactionFailedError",
    # Keys
    "KeyFormatter",
    "configure_default_formatters",
    "default_pk_formatter",
    "default_sk_formatter",
    "resolve_pk",
    "resolve_pk_from_keys",
    "resolve_sk",
    "resolve_sk_prefix",
    # Meta
    "KeySegment",
    "Meta",
    # Registry
    "Registry",
    "registry",
    # Repository
    "Repository",
    # Transaction
    "TransactionContext",
]
