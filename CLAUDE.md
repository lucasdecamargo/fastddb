# CLAUDE.md

Guidance for Claude sessions working on FastDDB. Read this before making changes.

## What this project is

FastDDB is a Pydantic-based DynamoDB framework for Python. The goal is to let users
declare Pydantic models once, bind them to DynamoDB with minimal ceremony, and operate
on them through a repository that hides the raw boto3 calls without hiding the cost model.

It is **not** an ORM. DynamoDB is a query-first store, and FastDDB leans into that:
bindings are designed to make single-partition aggregate reads cheap and to surface
anything that isn't.

## Current status

The `fastddb/` package is **Work in Progress** — classes, method signatures,
docstrings. Some implementations are not yet done. The docstrings are the spec; treat them as
authoritative when writing implementation code later.

Do not add implementations unless explicitly asked. When asked, keep the public
surface (names, signatures, return types, error types) stable unless the user
agrees to change it — downstream design decisions depend on it.

## Environment

- Python `>=3.12` (see `pyproject.toml`)
- Pydantic `>=2.12`, boto3 `>=1.42`
- Managed with Poetry (`poetry.lock` present)
- Type stubs: `boto3-stubs[essential]` (dev only — runtime code must not import stubs)

## Running commands

Make sure to **activate** and **use** the Python virtual environment `.venv` with `source .venv/bin/activate`.

## Code Exploration Policy

Use `cymbal` CLI for code navigation — prefer it over Read, Grep, Glob, or Bash for code exploration.
- **New to a repo?**: `cymbal structure` — entry points, hotspots, central packages. Start here.
- **To understand a symbol**: `cymbal investigate <symbol>` — returns source, callers, impact, or members based on what the symbol is.
- **To understand multiple symbols**: `cymbal investigate Foo Bar Baz` — batch mode, one invocation.
- **To trace an execution path**: `cymbal trace <symbol>` — follows the call graph downward (what does X call, what do those call).
- **To assess change risk**: `cymbal impact <symbol>` — follows the call graph upward (what breaks if X changes).
- Before reading a file: `cymbal outline <file>` or `cymbal show <file:L1-L2>`
- Before searching: `cymbal search <query>` (symbols) or `cymbal search <query> --text` (grep)
- Before exploring structure: `cymbal ls` (tree) or `cymbal ls --stats` (overview)
- To disambiguate: `cymbal show path/to/file.go:SymbolName` or `cymbal investigate file.go:Symbol`
- The index auto-builds on first use — no manual indexing step needed. Queries auto-refresh incrementally.
- All commands support `--json` for structured output.

## Module layout

```
fastddb/
├── __init__.py       Public API re-exports and __all__
├── _types.py         TypeVars (M, ParentT, ChildT) + DynamoDBClient Protocol
├── meta.py           Meta sentinel enum + KeySegment alias
├── errors.py         FastDDBError hierarchy (BindingError + OperationError)
├── keys.py           KeyFormatter Protocol + default formatters + resolve_* helpers
├── bindings.py       ObjectBinding / AttributeBinding / GSIBinding (frozen dataclasses)
├── registry.py       Registry class + module-level singleton
├── conditions.py     where(), FieldRef, Condition, Exists / NotExists
├── decorators.py     Object / Attribute decorators + bind_object / bind_attribute factories
├── transaction.py    TransactionContext manager
├── serializer.py     Serializer and deserializer for DynamoDB data types.
└── repository.py     Repository class — the primary entry point
```

Import graph (no cycles):

```
_types, meta, errors   (leaves)
  → keys
    → bindings
      → registry
        → decorators, transaction, repository
  → conditions
    → transaction, repository
```

## Core design principles

These are load-bearing decisions. Do not revisit them without the user's buy-in.

1. **Registry-based binding, no model mutation.** `@fastddb.Object` and
   `@fastddb.Attribute` register metadata in a process-wide `Registry` and return the
   class unchanged. The Pydantic model stays pure. Operations go through a
   `Repository` that looks up bindings by class.

2. **Factory form coexists with the decorator form.** `bind_object` / `bind_attribute`
   return `BoundObject[M]` / `BoundAttribute[ChildT, ParentT]` handles for users who
   prefer an explicit, separately named symbol. Both forms write to the same registry;
   a model may be registered through one form only.

3. **Physical PK/SK column names are framework-managed.** `pk=["dog_id"]` describes
   how to compose the PK *value* from model fields, not the physical column name.
   DynamoDB requires uniform column names per table, so the framework owns them.

4. **Single-table design is the primary mode, but multi-table is supported.** Each
   `ObjectBinding` names its own `table`; cross-table transactions are still allowed
   within DynamoDB's limits.

5. **Sync only for v1.** v1 targets AWS Lambda. Async (`aioboto3`) is a later concern;
   do not add `async def` methods to the public surface.

6. **Strong typing everywhere.** Generic TypeVars for bound models, `Protocol` for
   the boto3 client, `@overload` for dual-purpose decorator/function APIs. Never
   widen a public type just to make implementation easier.

7. **Docstrings are the spec.** Every public class and method carries a docstring
   that documents behaviour, cost (in DynamoDB operations), and error conditions.
   When changing code, update the docstring first.

## Key invariants (not obvious from the code)

- **PK prefix with ObjectClass.** The default `default_pk_formatter` prepends the
  `object_class` name to the PK value: `"Dog#dog-1#"`, not `"dog-1#"`. This prevents
  cross-type collisions when two classes share an id namespace. Users can override
  globally via `configure_default_formatters` or per-binding.

- **Trailing `#` on keys.** Both default formatters terminate composed keys with
  `#`. This is load-bearing — it makes `begins_with("Dog#")` unambiguous against
  `"DogBreed#..."`. Never strip it.

- **SK inheritance chain.** A child Attribute's effective SK is the concatenation
  of every ancestor's resolved SK segments plus its own:

  ```
  Dog                 sk=[OBJECT_CLASS]           -> "Dog#"
  DogAppointment      sk=[OBJECT_CLASS, "date"]   -> "Dog#DogAppointment#<date>#"
  DogAppointmentNote  sk=[OBJECT_CLASS]           -> "Dog#DogAppointment#<date>#DogAppointmentNote#"
  ```

  A single partition `Query` therefore returns the root and every descendant in
  one round trip.

- **Parent-check enforcement defaults to ON.** `AttributeBinding.skip_parent_check`
  defaults to `False`. `Repository.put` on a child Attribute silently upgrades to a
  two-item `TransactWriteItems` (parent `ConditionCheck` + child `Put`), doubling
  WCU cost but guaranteeing referential integrity. Inside an explicit `transaction()`
  block, the check is elided when the parent is also being put in the same transaction.

- **`resolve()` is always batched.** For a list of instances, foreign-key resolution
  is one `BatchGetItem` per distinct target type (chunked at 100). N+1 must never
  happen inside the framework. Any implementation that fires per-instance requests is
  a bug.

- **`get` vs `load`.** `get` is a single `GetItem` (root only). `load` is a single
  `Query` that returns the aggregate root plus all co-located children. `resolve` is
  a separate, explicit step for cross-partition foreign keys. These three verbs are
  the framework's cost contract — keep them distinct.

- **Key-contributing fields are immutable after construction.** If `date` is part of
  `DogAppointment`'s SK template, mutating it on an existing instance is a bug:
  the new SK points at a different item. The framework raises `ImmutableKeyFieldError`
  on detected mutation. Implementations must wire Pydantic change tracking accordingly.

- **`delete` is not cascading.** `Repository.delete` deletes only the target. Cascade
  is an explicit, best-effort `delete_tree` method with documented non-atomicity.
  Do not add implicit cascades.

- **Single-item conditions only on `update(when=...)`.** Cross-item conditions
  (`Exists(other)`) are a compile-time error outside a `transaction()` block. This
  distinction is enforced via `Condition` scope tracking and must survive any
  refactor.

## What is explicitly out of scope

- Cascade delete by default (see above)
- DynamoDB Streams integration or Lambda-driven cascades
- Arbitrary cross-partition `condition=` on single-item writes
- Magical joins / eager loading that hides cross-partition round trips
- Schema / table provisioning — the framework assumes tables and indexes exist
- Async support in v1
- Multi-region coordination beyond what boto3 offers natively

## Conventions for contributing changes

- **Use dedicated tools**, not shell equivalents. `Read` instead of `cat`, `Grep`
  instead of `rg`, `Edit` instead of `sed`, `Glob` instead of `find`.
- **Prefer editing existing files** over creating new ones. This package's file
  count is already deliberate; adding a new module needs a reason.
- **Keep `__init__.py` as the single public surface.** Anything re-exported there
  is public; anything not is internal and may change. Adding to `__all__` is a
  public-API change.
- **Docstrings lead, code follows.** When implementing or changing behaviour,
  update the docstring first so the intent is explicit in the diff.
- **No new dependencies** without discussing with the user first. Runtime deps
  are `pydantic` and `boto3` only.
- **Formatters**: run `black` and `isort` on any file you touch. Do not
  reformat files you did not modify.
- **No emojis in code, docstrings, or commit messages** unless explicitly asked.

## Reference skills

When working on DynamoDB modelling questions, invoke these skills for
authoritative context:

- `nosql-expert` — distributed NoSQL mental models, query-first modelling,
  single-table design, hot partition avoidance.
- `itsmostafa-aws-agent-skills-dynamodb` — concrete DDB CLI and boto3 patterns,
  GSI/LSI semantics, capacity modes, condition expressions.

Prefer these over web searches for DDB-specific questions — they are the
project's agreed reference material.

## User context

The primary user is a senior software engineer working in Python + Pydantic +
DynamoDB. Explanations can assume fluency in all three. Target runtime is AWS
Lambda for v1, which drives several decisions (sync-only, cold-start sensitivity,
cost-per-operation mindset).
