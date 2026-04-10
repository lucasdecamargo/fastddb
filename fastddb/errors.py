"""Exception hierarchy for FastDDB.

Every exception raised by the framework inherits from `FastDDBError`. Errors
split into two branches:

- `BindingError` — raised at import or registration time when a binding is
  malformed. These are developer errors that should fail fast and be fixed
  before any DynamoDB traffic.

- `OperationError` — raised at runtime when a DynamoDB operation fails or
  violates a framework invariant (missing parent, expired condition, key
  overflow, etc.).

All runtime errors wrap the underlying boto3 / botocore cause where
applicable, exposing it via the standard `__cause__` chain.
"""

from __future__ import annotations


class FastDDBError(Exception):
    """Root of the FastDDB exception hierarchy."""


# ---------------------------------------------------------------------------
# Binding-time errors
# ---------------------------------------------------------------------------


class BindingError(FastDDBError):
    """Base class for errors discovered while declaring or registering bindings.

    Raised eagerly at registration time (decorator application or explicit
    `bind_*` call) to surface misconfiguration before any DynamoDB traffic.
    """


class DuplicateBindingError(BindingError):
    """Raised when a Pydantic model is registered more than once.

    A model may hold at most one `ObjectBinding` or one `AttributeBinding`.
    Re-registration is disallowed to keep the registry deterministic.
    """


class MissingBindingError(BindingError):
    """Raised when an operation references a model that has no binding.

    Commonly surfaces when a caller forgets to import the module where the
    `@fastddb.Object` / `@fastddb.Attribute` decorator is applied.
    """


class InvalidKeyTemplateError(BindingError):
    """Raised when a PK/SK template is structurally invalid.

    Examples:
      - a string segment references a field that does not exist on the model
      - a segment's resolved value is not stringifiable
      - the final composed template produces an empty key
    """


class InvalidParentError(BindingError):
    """Raised when an `AttributeBinding` declares a parent that is not itself bound.

    Parents must be registered before their children. The framework refuses
    to accept a dangling parent reference to keep the parent chain traversable.
    """


class RegistryLockedError(BindingError):
    """Raised when a registration is attempted on a locked registry.

    Applications that call `Registry.lock()` at boot time receive this error
    on any late registration attempt, catching late-import bugs that would
    otherwise be silent.
    """


# ---------------------------------------------------------------------------
# Runtime operation errors
# ---------------------------------------------------------------------------


class OperationError(FastDDBError):
    """Base class for errors surfaced during a DynamoDB operation."""


class ItemAlreadyExistsError(OperationError):
    """Raised by `Repository.create` when the target item already exists.

    Corresponds to a DynamoDB `ConditionalCheckFailedException` on the
    `attribute_not_exists(PK)` condition that `create` applies.
    """


class ItemNotFoundError(OperationError):
    """Raised by `Repository.update` when the target item does not exist.

    Corresponds to a DynamoDB `ConditionalCheckFailedException` on the
    `attribute_exists(PK)` condition that `update` applies.
    """


class ConditionFailedError(OperationError):
    """Raised when a user-supplied `when=` condition evaluates false at the server.

    Distinct from `ItemAlreadyExistsError` / `ItemNotFoundError`: those
    indicate the framework's implicit existence guards; this indicates a
    user-written condition that the server rejected.
    """


class ParentNotFoundError(OperationError):
    """Raised on a child Attribute write when parent-existence enforcement fails.

    Signals that the framework attempted to write an Attribute whose binding
    has `skip_parent_check=False` but the parent item is absent from
    DynamoDB. The failing `ConditionCheck` is part of an auto-generated
    `TransactWriteItems`.
    """


class TransactionFailedError(OperationError):
    """Raised when a `TransactWriteItems` call fails at the server.

    Exposes per-item failure reasons via the `cancellation_reasons`
    attribute when available from the underlying boto3 response.
    """


class KeyLengthError(OperationError):
    """Raised when a composed PK or SK exceeds DynamoDB's byte budget.

    DynamoDB hard limits: PK <= 2048 bytes, SK <= 1024 bytes. The framework
    checks the composed length before every write and fails fast here rather
    than letting boto3 surface an opaque `ValidationException`.
    """


class KeyCollisionError(OperationError):
    """Raised when a key-contributing field value conflicts with the delimiter.

    The default formatters use `#` as a segment delimiter. A user-supplied
    value that itself contains `#` cannot be safely embedded without
    escaping and is rejected at put time to avoid silent key aliasing.
    """


class ImmutableKeyFieldError(OperationError):
    """Raised when a key-contributing field is mutated after model construction.

    Fields that participate in PK/SK composition are identity fields:
    changing them is effectively a delete + insert at a new key, not an
    update. The framework detects mutation attempts via Pydantic's change
    tracking and fails loudly.
    """
