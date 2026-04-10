"""Shared type variables and structural protocols used across FastDDB modules.

Centralising these here prevents circular imports and gives every module a
single source of truth for generic parameters.
"""

from __future__ import annotations

from typing import Any, Protocol, TypeVar

from pydantic import BaseModel

M = TypeVar("M", bound=BaseModel)
"""Generic type variable bound to any Pydantic model.

Used by any function or class that operates uniformly on an arbitrary bound
Pydantic model without caring whether it is an Object or an Attribute.
"""

ParentT = TypeVar("ParentT", bound=BaseModel)
"""Type variable for a parent Pydantic model in an Object/Attribute relationship."""

ChildT = TypeVar("ChildT", bound=BaseModel)
"""Type variable for a child Pydantic model bound as an Attribute."""


class DynamoDBClient(Protocol):
    """Structural protocol matching the subset of the boto3 DynamoDB client used by FastDDB.

    Typing via a Protocol lets FastDDB avoid a hard dependency on boto3 type
    stubs while still giving static type checkers meaningful signatures for
    the operations the framework actually invokes.

    Any object exposing these methods — a real boto3 client, a moto fake, or
    a hand-rolled test double — is accepted wherever `DynamoDBClient` is
    declared.
    """

    def get_item(self, **kwargs: Any) -> dict[str, Any]: ...
    def put_item(self, **kwargs: Any) -> dict[str, Any]: ...
    def update_item(self, **kwargs: Any) -> dict[str, Any]: ...
    def delete_item(self, **kwargs: Any) -> dict[str, Any]: ...
    def query(self, **kwargs: Any) -> dict[str, Any]: ...
    def batch_get_item(self, **kwargs: Any) -> dict[str, Any]: ...
    def batch_write_item(self, **kwargs: Any) -> dict[str, Any]: ...
    def transact_write_items(self, **kwargs: Any) -> dict[str, Any]: ...
