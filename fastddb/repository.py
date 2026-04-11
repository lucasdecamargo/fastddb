"""The Repository: primary entry point for DynamoDB operations.

A `Repository` wraps a boto3 DynamoDB client and translates object-based
operations into the underlying DDB API calls, resolving bindings through
the registry on every call.

Operation catalog (grouped by cost characteristics)
---------------------------------------------------

Single-item reads (1 GetItem)::

    get(Model, **keys)           # lookup by key fields
    get(instance)                # refetch an existing instance

Partition reads (1 Query, paginated)::

    load(Model, **keys)          # aggregate root + all co-located children
    children(Child, of=parent)   # stream of child Attributes
    query(Model, ..., index=...) # primary or GSI query with filters

Cross-partition foreign-key resolution (batched)::

    resolve(instance, *fields)           # 1 GetItem per target type
    resolve(list_of_instances, *fields)  # 1 BatchGetItem per target type

Single-item writes (1 PutItem / DeleteItem — or 1 TransactWriteItems of
two items when parent-check enforcement applies)::

    put(obj)                      # unconditional upsert
    create(obj)                   # attribute_not_exists condition
    update(obj, when=...)         # attribute_exists condition + optional same-item
    delete(obj)                   # idempotent, no cascade

Best-effort cascade (explicit, paginated, non-atomic)::

    delete_tree(obj)              # N Queries + M BatchWriteItem batches

Atomic multi-item (1 TransactWriteItems per commit)::

    with repo.transaction() as t: ...

Parent-check semantics
----------------------
When a child Attribute is written and its binding has
`skip_parent_check=False` (the default), the operation is transparently
upgraded to a two-item `TransactWriteItems`:

    ConditionCheck(parent, attribute_exists(PK))
    Put(child)

This doubles WCU cost vs. a plain `PutItem` but guarantees referential
integrity. Applications that need raw throughput and can tolerate the
risk may opt out per-binding with `skip_parent_check=True`, or per-call
is not currently supported (add at binding-time only to keep behaviour
predictable).

Inside an explicit `transaction()` block, parent checks are deduplicated:
if the parent is also being put in the same transaction, the implicit
`ConditionCheck` is omitted because the parent's own `Put` already
guarantees existence after atomic commit.
"""

from __future__ import annotations

from contextlib import AbstractContextManager
from typing import Any, Iterator, overload

from pydantic import BaseModel

from ._types import DynamoDBClient, M
from .conditions import Condition
from .registry import Registry
from .transaction import TransactionContext


class Repository:
    """Object-based DynamoDB repository backed by a boto3 DynamoDB client.

    Args:
        ddb_client: A boto3 DynamoDB low-level client (not a resource).
            The framework uses the low-level client so that it can
            construct `ConditionExpression` and `TransactWriteItems`
            requests directly without additional marshalling layers.
        registry: Optional binding registry. Defaults to the module-level
            `fastddb.registry` singleton. Pass a custom registry for
            test isolation or multi-tenant scenarios.
    """

    def __init__(
        self,
        ddb_client: DynamoDBClient,
        *,
        registry: Registry | None = None,
    ) -> None:
        """Initialize the Repository with a DynamoDB client and optional registry.

        Args:
            ddb_client: A boto3 DynamoDB low-level client (not a resource).
            registry: Optional binding registry. Defaults to the module-level
                `fastddb.registry` singleton.
        """
        self._client = ddb_client
        from .registry import registry as default_registry

        self._registry = registry if registry is not None else default_registry

    # ------------------------------------------------------------------
    # Single-item reads
    # ------------------------------------------------------------------

    @overload
    def get(self, model: type[M], /, **keys: Any) -> M | None: ...

    @overload
    def get(self, instance: M, /) -> M | None: ...

    def get(self, model_or_instance, /, **keys):  # type: ignore[no-untyped-def]
        """Fetch a single item by its composed primary key.

        Two calling conventions:

        1. **By class + key fields** — supply the key-contributing field
           values as keyword arguments:

               repo.get(Dog, dog_id="dog-1")

        2. **By instance** — pass an existing (possibly stale) instance
           to refetch; the composed PK is taken from the instance's
           current field values:

               repo.get(rocky)

        Returns the deserialised instance, or `None` if the item does
        not exist. Co-located children are NOT populated; use `load()`
        for the full aggregate.

        Cost: 1 `GetItem`.
        """
        from boto3.dynamodb.types import TypeDeserializer as _BotoDeserializer

        from .keys import (resolve_pk, resolve_pk_from_keys, resolve_sk,
                           resolve_sk_prefix)

        if isinstance(model_or_instance, type):
            # Called as: repo.get(Model, field=value, ...)
            model = model_or_instance
            pk_value = resolve_pk_from_keys(model, **keys)
            sk_value = resolve_sk_prefix(model, **keys)
        else:
            # Called as: repo.get(instance)
            instance = model_or_instance
            model = type(instance)
            pk_value = resolve_pk(instance)
            sk_value = resolve_sk(instance)

        from .bindings import ObjectBinding

        # Resolve the table from the root ObjectBinding; Attributes inherit it.
        current = model
        while True:
            b = self._registry.get(current)
            if isinstance(b, ObjectBinding):
                root_binding = b
                break
            current = b.parent  # type: ignore[union-attr]

        response = self._client.get_item(
            TableName=root_binding.table,
            Key={
                "pk": {"S": pk_value},
                "sk": {"S": sk_value},
            },
        )

        item = response.get("Item")
        if item is None:
            return None

        _deser = _BotoDeserializer()
        python_dict = {k: _deser.deserialize(v) for k, v in item.items()}
        python_dict.pop("pk", None)
        python_dict.pop("sk", None)
        return model.model_validate(python_dict)

    # ------------------------------------------------------------------
    # Aggregate / partition read
    # ------------------------------------------------------------------

    @overload
    def load(self, model: type[M], /, **keys: Any) -> M | None: ...

    @overload
    def load(self, instance: M, /) -> M | None: ...

    def load(self, model_or_instance, /, **keys):  # type: ignore[no-untyped-def]
        """Load an aggregate root and all co-located child Attributes in one Query.

        Walks the root's partition with a single `Query` call and
        deserialises every returned item into either the root model or
        a registered child Attribute type. Children are attached to the
        returned instance as nested fields — list-typed for Attributes
        that allow multiple instances per parent (e.g. appointments),
        single-valued for Attributes with a scalar SK (e.g. DogOwner).

        Cross-partition `entity_class` links are NOT followed. Call
        `resolve()` afterwards to expand them in a second, batched
        round trip.

        Returns `None` if the partition contains no items at all.

        Cost: 1 `Query`. Pagination is applied automatically if the
        partition exceeds the 1 MB page limit, but a warning is emitted
        because an aggregate root partition that large suggests the
        data model needs to split the aggregate.
        """
        ...

    # ------------------------------------------------------------------
    # Cross-partition foreign-key resolution
    # ------------------------------------------------------------------

    @overload
    def resolve(self, target: M, /, *fields: str) -> M: ...

    @overload
    def resolve(self, target: list[M], /, *fields: str) -> list[M]: ...

    def resolve(self, target, /, *fields):  # type: ignore[no-untyped-def]
        """Follow foreign-key Attributes into their target entities.

        For each field in `fields`, the framework looks up the
        Attribute binding's `entity_class`, collects the target keys
        across every instance in `target`, deduplicates them, and
        issues one `BatchGetItem` per distinct target type (chunked at
        the DDB 100-item limit). Results are attached to each instance
        as nested fields in place.

        Never fires per-instance requests — resolution is always
        batched across the input set. Safe to call on the materialised
        output of `query()` or `children()`.

        When `fields` is empty, every Attribute on the target model
        with a declared `entity_class` is resolved.

        Returns the same `target` (single instance or list) for
        chaining, with the resolved fields populated.

        Cost:
            - Single instance, N distinct target types: N `GetItem`s.
            - List of K instances, N distinct target types: N
              `BatchGetItem` calls (plus chunking if K > 100 per type).
        """
        ...

    # ------------------------------------------------------------------
    # Range reads
    # ------------------------------------------------------------------

    def children(
        self,
        child: type[M],
        *,
        of: BaseModel,
        limit: int | None = None,
        reverse: bool = False,
        batch_size: int = 100,
    ) -> Iterator[M]:
        """Lazily iterate children of type `child` under a parent instance.

        Builds a `Query` scoped to the parent's PK with an SK
        `begins_with` constraint matching the fully-qualified SK prefix
        of `child`. Pages automatically using `LastEvaluatedKey` — safe
        for arbitrarily large result sets.

        Args:
            child: The child Attribute class to iterate.
            of: The parent instance whose partition to scan. The
                parent's PK is composed from its current field values.
            limit: Optional hard cap on the total number of items
                yielded. Pagination stops after `limit` results.
            reverse: If True, iterate descending by SK
                (`ScanIndexForward=False`). Useful for "most recent
                first" queries on time-keyed attributes.
            batch_size: Size hint for each underlying `Query` page.
                Does not affect the total number of yielded items,
                only the number of round trips.

        Yields: instances of `child`, deserialised from DDB items.

        Cost: ceil(total / batch_size) `Query` pages.
        """
        ...

    def query(
        self,
        model: type[M],
        *,
        index: str | None = None,
        condition: Condition | None = None,
        limit: int | None = None,
        reverse: bool = False,
        batch_size: int = 100,
        **keys: Any,
    ) -> Iterator[M]:
        """Query the base table or a GSI and stream matching instances.

        When `index` is `None`, queries the base table. The `keys`
        keyword arguments must fully specify the PK template; the SK
        may be partially specified to produce a range scan.

        When `index` names a GSI registered on `model`'s binding, the
        query uses that GSI's PK/SK templates instead. The index must
        already exist physically in DynamoDB.

        An optional `condition` is applied as a server-side
        `FilterExpression`. Note that FilterExpression runs AFTER the
        key read and does not reduce RCU consumption — use it for
        convenience only, not for performance.

        Args:
            model: The model class to query. Must have a registered
                Object binding.
            index: Logical GSI name, or `None` for the base table.
            condition: Optional same-item filter expression.
            limit: Optional hard cap on total yielded items.
            reverse: If True, iterate descending by SK.
            batch_size: Per-page size hint.
            **keys: Key-contributing field values. Must fully specify
                the PK; SK may be partial.

        Yields: matching instances, deserialised lazily.

        Cost: ceil(total / batch_size) `Query` pages.
        """
        ...

    # ------------------------------------------------------------------
    # Single-item writes
    # ------------------------------------------------------------------

    def put(self, obj: BaseModel) -> None:
        """Unconditional upsert.

        For root Objects and Attributes with `skip_parent_check=True`,
        this is a single `PutItem`.

        For Attributes with enforced parent check (the default), the
        operation is transparently upgraded to a two-item
        `TransactWriteItems` containing a `ConditionCheck` on the
        parent plus the child's `Put`. This doubles WCU cost but
        guarantees the parent exists at the moment the child is
        written.

        Cost: 1 `PutItem` or 1 `TransactWriteItems` of 2 items.

        Raises:
            ParentNotFoundError: if parent-check enforcement is active
                and the parent does not exist.
            TransactionFailedError: if the upgraded transaction fails
                for another reason.
        """
        from botocore.exceptions import ClientError

        from .bindings import AttributeBinding, ObjectBinding
        from .errors import ParentNotFoundError, TransactionFailedError
        from .keys import default_pk_formatter, default_sk_formatter, resolve_pk, resolve_sk
        from .meta import Meta
        from .serializer import serialize

        binding = self._registry.get(type(obj))

        pk_value = resolve_pk(obj)
        sk_value = resolve_sk(obj)

        item_dict = obj.model_dump(mode="json")
        item_dict["pk"] = pk_value
        item_dict["sk"] = sk_value
        serialized_item = serialize(item_dict)

        # Walk up to root ObjectBinding to get the table name.
        current = type(obj)
        while True:
            b = self._registry.get(current)
            if isinstance(b, ObjectBinding):
                root_binding = b
                break
            current = b.parent  # type: ignore[union-attr]

        # For AttributeBinding with parent-check enabled, use TransactWriteItems.
        if isinstance(binding, AttributeBinding) and not binding.skip_parent_check:
            # Compute parent's PK and SK from the child instance's fields.
            parent_chain = self._registry.parent_chain(binding.parent)
            parent_root = parent_chain[0]
            assert isinstance(parent_root, ObjectBinding)

            pk_fmt = parent_root.pk_formatter or default_pk_formatter
            sk_fmt = parent_root.sk_formatter or default_sk_formatter

            parent_pk_segments: list[str] = []
            for seg in parent_root.pk:
                if seg == Meta.OBJECT_CLASS:
                    continue
                elif isinstance(seg, str):
                    parent_pk_segments.append(str(getattr(obj, seg)))

            parent_pk = pk_fmt(parent_pk_segments, parent_root.object_class)

            parent_sk_segments: list[str] = []
            for level in parent_chain:
                for seg in level.sk:
                    if seg == Meta.OBJECT_CLASS:
                        parent_sk_segments.append(level.object_class)
                    elif isinstance(seg, str):
                        parent_sk_segments.append(str(getattr(obj, seg)))

            parent_sk = sk_fmt(parent_sk_segments, parent_root.object_class)

            try:
                self._client.transact_write_items(
                    TransactItems=[
                        {
                            "ConditionCheck": {
                                "TableName": root_binding.table,
                                "Key": {
                                    "pk": {"S": parent_pk},
                                    "sk": {"S": parent_sk},
                                },
                                "ConditionExpression": "attribute_exists(pk)",
                            }
                        },
                        {
                            "Put": {
                                "TableName": root_binding.table,
                                "Item": serialized_item,
                            }
                        },
                    ]
                )
            except ClientError as exc:
                code = exc.response["Error"]["Code"]
                if code == "TransactionCanceledException":
                    reasons = exc.response.get("CancellationReasons", [])
                    # First item is the ConditionCheck on the parent.
                    if reasons and reasons[0].get("Code") == "ConditionalCheckFailed":
                        raise ParentNotFoundError(
                            f"Parent {binding.parent.__name__!r} not found "
                            f"(pk={parent_pk!r}, sk={parent_sk!r})."
                        ) from exc
                    raise TransactionFailedError(
                        f"TransactWriteItems failed: {exc}"
                    ) from exc
                raise
        else:
            self._client.put_item(
                TableName=root_binding.table,
                Item=serialized_item,
            )

    def create(self, obj: BaseModel) -> None:
        """Put with `attribute_not_exists(PK)` — fails if the item already exists.

        Parent-check enforcement applies exactly as in `put`: for child
        Attributes with the check enabled, this becomes a two-item
        transaction combining the parent `ConditionCheck` with the
        conditional `Put`.

        Raises:
            ItemAlreadyExistsError: if the item already exists.
            ParentNotFoundError: if parent-check enforcement is active
                and the parent does not exist.

        Cost: 1 `PutItem` or 1 `TransactWriteItems` of 2 items.
        """
        from botocore.exceptions import ClientError

        from .errors import ItemAlreadyExistsError
        from .keys import resolve_pk, resolve_sk
        from .serializer import serialize

        binding = self._registry.get_object(type(obj))

        pk_value = resolve_pk(obj)
        sk_value = resolve_sk(obj)

        item_dict = obj.model_dump(mode="json")
        item_dict["pk"] = pk_value
        item_dict["sk"] = sk_value

        serialized_item = serialize(item_dict)

        try:
            self._client.put_item(
                TableName=binding.table,
                Item=serialized_item,
                ConditionExpression="attribute_not_exists(pk)",
            )
        except ClientError as exc:
            if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
                raise ItemAlreadyExistsError(
                    f"Item already exists: {pk_value}"
                ) from exc
            raise

    def update(
        self,
        obj: BaseModel,
        *,
        when: Condition | None = None,
    ) -> None:
        """Put with `attribute_exists(PK)` — fails if the item does not exist.

        The optional `when` parameter must be a *same-item* condition
        (built via `where(Model).field ...`). Passing a cross-item
        condition raises `BindingError` at compile time — cross-item
        checks are only valid inside `transaction()`.

        Does NOT perform a parent-check even for Attributes: an
        Attribute that is being updated necessarily already exists,
        which implies the parent existed at least at the time the
        Attribute was created. If the invariant needs re-validation,
        use `transaction()` with an explicit `ensure(Exists(parent))`.

        Raises:
            ItemNotFoundError: if the item does not exist.
            ConditionFailedError: if `when` evaluates false.

        Cost: 1 `PutItem`.
        """
        ...

    @overload
    def delete(self, model: type[M], /, **keys: Any) -> None: ...

    @overload
    def delete(self, instance: BaseModel, /) -> None: ...

    def delete(self, model_or_instance, /, **keys) -> None:  # type: ignore[no-untyped-def]
        """Delete the item identified by the composed key.

        Two calling conventions:

        1. **By class + key fields** — supply the key-contributing field
           values as keyword arguments; no instance fetch required:

               repo.delete(Project, project_id="proj-1")

        2. **By instance** — pass an existing instance; the composed key
           is taken from its current field values:

               repo.delete(project)

        Idempotent: deleting a non-existent item is a success, by
        contract. Does NOT cascade to child Attributes — orphaned
        children remain in the partition. Use `delete_tree()` for an
        explicit best-effort cascade.

        Cost: 1 `DeleteItem`.
        """
        from .keys import resolve_pk, resolve_pk_from_keys, resolve_sk, resolve_sk_prefix
        from .serializer import serialize

        if isinstance(model_or_instance, type):
            model = model_or_instance
            pk_value = resolve_pk_from_keys(model, **keys)
            sk_value = resolve_sk_prefix(model, **keys)
        else:
            instance = model_or_instance
            model = type(instance)
            pk_value = resolve_pk(instance)
            sk_value = resolve_sk(instance)

        binding = self._registry.get_object(model)

        self._client.delete_item(
            TableName=binding.table,
            Key=serialize({"pk": pk_value, "sk": sk_value}),
        )

    # ------------------------------------------------------------------
    # Cascade delete
    # ------------------------------------------------------------------

    def delete_tree(
        self,
        obj: BaseModel,
        *,
        soft_limit: int = 1000,
    ) -> int:
        """Best-effort cascade delete of `obj` and all its co-located descendants.

        Walks the partition via paginated `Query`, then issues
        `BatchWriteItem` delete batches (chunked at 25 items per
        DynamoDB's limit) until the partition is drained.

        **Not atomic.** A partial failure leaves partial state; the
        returned count reflects what was actually deleted before the
        error. **Not race-free**: a concurrent writer can insert new
        items after the scan phase and those items will not be
        deleted.

        Emits a warning via the framework logger if the scanned
        partition count exceeds `soft_limit`; the operation still
        proceeds. Callers that need hard bounds should iterate
        `children()` themselves and delete in controlled chunks.

        Args:
            obj: The root instance whose partition to cascade-delete.
            soft_limit: Log-warning threshold for scanned item count.

        Returns:
            The total number of items successfully deleted.

        Cost: ceil(N / page_size) `Query` pages + ceil(N / 25)
        `BatchWriteItem` calls.
        """
        ...

    # ------------------------------------------------------------------
    # Transactions
    # ------------------------------------------------------------------

    def transaction(self) -> AbstractContextManager[TransactionContext]:
        """Open a transactional context that commits on exit.

        Operations queued inside the `with` block are executed as a
        single `TransactWriteItems` when the block exits normally. If
        the block raises, nothing is committed and the original
        exception propagates.

        Subject to DynamoDB transaction limits:
          - max 100 items per transaction
          - max 4 MB total payload
          - 2× WCU cost vs non-transactional writes
          - all items must share the same AWS region

        Parent-check deduplication is handled automatically: if a
        child Attribute and its parent are both put in the same
        transaction, the implicit parent `ConditionCheck` is omitted
        because the parent's own `Put` already guarantees existence
        after the atomic commit.

        Example::

            with repo.transaction() as t:
                t.ensure(fastddb.Exists(Dog, dog_id="dog-1"))
                t.put(appointment_1)
                t.put(appointment_2)

        Raises:
            TransactionFailedError: if the committed transaction is
                rejected by DynamoDB (condition failures, item-limit
                exceeded, etc.).
        """
        ...
