# ADR 0002: Incident Persistence

- Status: accepted
- Date: 2026-11-12

## Context

Incidents need durable storage before an agent can investigate them. HTTP input,
database structure, and transaction ownership must be explicit and testable.

## Decision

Use UUID primary keys, required text fields, PostgreSQL timezone-aware timestamps,
and string severity/status values protected by database check constraints.
Request schemas reject blank text, unknown fields, timezone-free timestamps,
empty patches, and explicit nulls. New incidents start OPEN.

Routes own transactions and commit before returning success. Repositories flush
and refresh rows without committing. PATCH locks the selected row for the
transaction and changes only supplied fields. Pagination uses limit/offset and a
stable created-time/UUID order, with optional service, severity, and status filters.

Integration tests use fresh PostgreSQL databases and the actual Alembic migration.
CI provisions PostgreSQL and always runs them.

## Alternatives

Native PostgreSQL enums would constrain values but require more involved schema
changes. Check constraints are sufficient at this stage. Optimistic versioning
could reject stale operator updates; row locks cover distinct-field concurrent
patches with less API complexity. Cursor pagination would handle large datasets
better but adds machinery the current dataset does not require.

## Consequences

The API can persist incidents independently of a model or simulator. Updates to
the same field use the last writer, and pagination can shift during inserts.
No incident lifecycle policy is imposed yet. `updated_at` is managed by the ORM,
so direct SQL writers must maintain it explicitly. High-volume or external-facing
requirements will need additional design.
