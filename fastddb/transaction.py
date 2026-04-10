"""Transactional context manager for multi-item atomic operations.

A `TransactionContext` collects write operations and condition assertions
while the context is open, then executes them as a single
`TransactWriteItems` call on exit. If the context exits via an exception,
nothing is committed.

Parent-existence enforcement inside a transaction
-------------------------------------------------
When a child Attribute is queued, the framework inspects the pending
operations and:

- **Omits** the parent `ConditionCheck` if the parent is also being put
  (via `put` / `create`) in the same transaction — the parent's own `Put`
  already guarantees existence after the atomic commit.
- **Inserts** the parent `ConditionCheck` automatically otherwise, unless
  the Attribute's binding has `skip_parent_check=True`.

This keeps the common "create root + children together" case at one
TransactWriteItems call with no redundant checks, while still enforcing
referential integrity when a child is added to a pre-existing parent.

DynamoDB limits
---------------
- Max 100 items per transaction
- Max 4 MB total payload
- 2× WCU cost compared with non-transactional writes
- All items must live in the same AWS region

The framework tracks the pending count and raises `TransactionFailedError`
with a clear message before dispatching if the limit would be exceeded.
"""

from __future__ import annotations

from types import TracebackType
from typing import Self

from pydantic import BaseModel

from ._types import DynamoDBClient
from .conditions import Condition
from .registry import Registry


class TransactionContext:
    """Collects write operations for atomic commit via `TransactWriteItems`.

    Created by `Repository.transaction()`; not meant to be instantiated
    directly. The context manager protocol (`__enter__` / `__exit__`) is
    implemented here so the repository can yield it from a plain method
    without needing `contextlib.contextmanager`.

    Attributes:
        pending: Number of items currently queued in the transaction.
            Includes implicit parent `ConditionCheck` entries.
    """

    pending: int

    def __init__(
        self,
        ddb_client: DynamoDBClient,
        *,
        registry: Registry,
    ) -> None: ...

    # ------------------------------------------------------------------
    # Context manager protocol
    # ------------------------------------------------------------------

    def __enter__(self) -> Self: ...

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> bool:
        """Commit the transaction on normal exit; discard on exception.

        On normal exit, dispatches a single `TransactWriteItems` call with
        all queued operations. On exception, silently discards the queued
        operations and lets the original exception propagate. Returns
        False in both cases so exceptions are never suppressed.

        Raises:
            TransactionFailedError: if the `TransactWriteItems` call is
                rejected by DynamoDB (failed conditions, item limit
                exceeded, etc.). The underlying boto3 error is chained
                via `__cause__`.
        """
        ...

    # ------------------------------------------------------------------
    # Queued operations
    # ------------------------------------------------------------------

    def put(self, obj: BaseModel) -> None:
        """Queue an unconditional `Put` of `obj`.

        For child Attributes with enforced parent check, also queues an
        implicit parent `ConditionCheck` — unless the parent is already
        being put in the same transaction, in which case the check is
        skipped as redundant.
        """
        ...

    def create(self, obj: BaseModel) -> None:
        """Queue a `Put` with `attribute_not_exists(PK)` condition.

        Fails the entire transaction at commit time if the target item
        already exists. Parent-existence enforcement applies exactly as
        in `put`.
        """
        ...

    def update(
        self,
        obj: BaseModel,
        *,
        when: Condition | None = None,
    ) -> None:
        """Queue a `Put` with `attribute_exists(PK)` condition.

        Optional `when` is a same-item condition ANDed onto the implicit
        existence check. Cross-item conditions are rejected at queue time.
        """
        ...

    def delete(self, obj: BaseModel) -> None:
        """Queue a `Delete` on `obj`.

        Does NOT cascade to child Attributes, even inside a transaction.
        Cascade is always an explicit operation; see
        `Repository.delete_tree`.
        """
        ...

    def ensure(self, condition: Condition) -> None:
        """Queue a standalone `ConditionCheck` with no associated write.

        Used to gate the entire transaction on the state of another item
        without modifying that item. Compiles to a `ConditionCheck`
        entry in the outgoing `TransactWriteItems`.

        The provided `condition` must have cross-item scope; passing a
        same-item `where()` expression raises at queue time.

        Example:
            with repo.transaction() as t:
                t.ensure(fastddb.Exists(Dog, dog_id="dog-1"))
                t.put(appointment_1)
                t.put(appointment_2)
        """
        ...
