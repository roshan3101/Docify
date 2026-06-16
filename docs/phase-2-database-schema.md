# Phase 2: Database Schema Design

---

## 1. Goal

Design the PostgreSQL schema that makes Phase 1's architecture real. Every table decision here has downstream consequences on query performance, scalability, and operational complexity. The schema must support event sourcing, snapshotting, permissions, audit logs, and presence — while remaining queryable at scale.

---

## 2. ER Diagram

```
┌─────────────────────┐
│        users        │
├─────────────────────┤
│ id (UUID) PK        │
│ email (UNIQUE)      │
│ name                │
│ avatar_url          │
│ password_hash       │
│ created_at          │
│ updated_at          │
└────────┬────────────┘
         │ 1
         │
         │ owns many
         │
         │ N
┌────────▼────────────┐          ┌──────────────────────────┐
│      documents      │          │    document_permissions   │
├─────────────────────┤    N     ├──────────────────────────┤
│ id (UUID) PK        ├──────────┤ id (UUID) PK             │
│ title               │          │ document_id (FK)         │
│ owner_id (FK→users) │          │ user_id (FK→users)       │
│ current_snapshot_id │          │ role (ENUM)              │
│ created_at          │          │ granted_by (FK→users)    │
│ updated_at          │          │ granted_at               │
│ deleted_at          │          │ UNIQUE(document_id,      │
└────────┬────────────┘          │        user_id)          │
         │ 1                     └──────────────────────────┘
         │
         ├─────────────────────────────────────┐
         │                                     │
         │ N                                   │ N
┌────────▼────────────┐          ┌─────────────▼────────────┐
│   document_events   │          │   document_snapshots      │
├─────────────────────┤          ├──────────────────────────┤
│ id (UUID) PK        │          │ id (UUID) PK             │
│ document_id (FK)    │◄─────────┤ document_id (FK)         │
│ user_id (FK→users)  │          │ content (JSONB)          │
│ sequence_number     │          │ sequence_number          │
│ operation_type(ENUM)│          │ created_at               │
│ operation_payload   │          │ created_by (FK→users)    │
│   (JSONB)           │          └──────────────────────────┘
│ client_seq          │
│ idempotency_key     │          ┌──────────────────────────┐
│ parent_event_id(FK) │          │       audit_logs         │
│ created_at          │          ├──────────────────────────┤
│                     │          │ id (UUID) PK             │
│ UNIQUE(document_id, │          │ document_id (FK)         │
│   sequence_number)  │          │ user_id (FK→users)       │
│ UNIQUE(document_id, │          │ action (ENUM)            │
│   idempotency_key)  │          │ metadata (JSONB)         │
└─────────────────────┘          │ ip_address               │
                                 │ created_at               │
                                 └──────────────────────────┘
```

---

## 3. Table Designs (Detailed)

### `users`

| Column | Type | Constraints |
|---|---|---|
| id | UUID | PRIMARY KEY DEFAULT gen_random_uuid() |
| email | TEXT | NOT NULL UNIQUE |
| name | TEXT | NOT NULL |
| avatar_url | TEXT | |
| password_hash | TEXT | NOT NULL |
| created_at | TIMESTAMPTZ | NOT NULL DEFAULT now() |
| updated_at | TIMESTAMPTZ | NOT NULL DEFAULT now() |

UUID over BIGSERIAL — documents and events will reference users across distributed contexts, and UUIDs avoid coordination for ID generation.

---

### `documents`

| Column | Type | Constraints |
|---|---|---|
| id | UUID | PRIMARY KEY DEFAULT gen_random_uuid() |
| title | TEXT | NOT NULL DEFAULT 'Untitled' |
| owner_id | UUID | NOT NULL REFERENCES users(id) |
| current_snapshot_id | UUID | REFERENCES document_snapshots(id) |
| created_at | TIMESTAMPTZ | NOT NULL DEFAULT now() |
| updated_at | TIMESTAMPTZ | NOT NULL DEFAULT now() |
| deleted_at | TIMESTAMPTZ | — soft delete |

**Why `deleted_at` instead of hard delete?**
Soft delete preserves audit history. Hard deletes are irreversible and remove forensic value. A user following a shared link should get "document deleted" not a 500 error.

**Why `current_snapshot_id`?**
A document load becomes: fetch this snapshot → fetch events after its sequence number. Without this pointer you'd query `document_snapshots` separately — two round trips vs. one.

---

### `document_events` ← most critical table

| Column | Type | Constraints |
|---|---|---|
| id | UUID | PRIMARY KEY DEFAULT gen_random_uuid() |
| document_id | UUID | NOT NULL REFERENCES documents(id) |
| user_id | UUID | NOT NULL REFERENCES users(id) |
| sequence_number | BIGINT | NOT NULL |
| operation_type | TEXT | NOT NULL — 'INSERT' \| 'DELETE' \| 'FORMAT' \| 'UNDO' \| 'REDO' |
| operation_payload | JSONB | NOT NULL |
| client_seq | BIGINT | NOT NULL — client-assigned, used for OT |
| idempotency_key | TEXT | NOT NULL — prevents duplicate ops on retry |
| parent_event_id | UUID | REFERENCES document_events(id) |
| created_at | TIMESTAMPTZ | NOT NULL DEFAULT now() |

**Unique constraints:**
- `UNIQUE (document_id, sequence_number)`
- `UNIQUE (document_id, idempotency_key)`

**`sequence_number`:** Server-assigned, monotonically increasing per document. This is the serialization point — every op gets a position in total order. The unique constraint is the database-level guard against duplicates, even under race conditions.

**`idempotency_key`:** Client generates this (UUID) before sending an op. If the network drops after the server persists but before the ACK reaches the client, the client retries. Without this, you'd insert the same edit twice.

**`parent_event_id`:** For UNDO/REDO — links the inverse operation back to the original. Enables undo tree traversal without scanning all events.

**`operation_payload` JSONB examples:**
```json
INSERT: { "position": 42, "chars": "hello", "attributes": {} }
DELETE: { "position": 42, "length": 5 }
FORMAT: { "position": 10, "length": 20, "attributes": { "bold": true } }
UNDO:   { "inverse_of": "<event_id>", "operation": { ... } }
```

---

### `document_snapshots`

| Column | Type | Constraints |
|---|---|---|
| id | UUID | PRIMARY KEY DEFAULT gen_random_uuid() |
| document_id | UUID | NOT NULL REFERENCES documents(id) |
| content | JSONB | NOT NULL — full document state |
| sequence_number | BIGINT | NOT NULL — "reflects all events up to N" |
| created_at | TIMESTAMPTZ | NOT NULL DEFAULT now() |
| created_by | UUID | REFERENCES users(id) — NULL = system-generated |

**`content` structure (Quill Delta format):**
```json
{
  "ops": [
    { "insert": "Hello World\n" },
    { "insert": "Some bold text", "attributes": { "bold": true } }
  ]
}
```

---

### `document_permissions`

| Column | Type | Constraints |
|---|---|---|
| id | UUID | PRIMARY KEY DEFAULT gen_random_uuid() |
| document_id | UUID | NOT NULL REFERENCES documents(id) |
| user_id | UUID | NOT NULL REFERENCES users(id) |
| role | TEXT | NOT NULL — 'OWNER' \| 'EDITOR' \| 'COMMENTER' \| 'VIEWER' |
| granted_by | UUID | NOT NULL REFERENCES users(id) |
| granted_at | TIMESTAMPTZ | NOT NULL DEFAULT now() |

**Unique constraint:** `UNIQUE (document_id, user_id)`

**Why not a bitmask for roles?** Bitmasks are compact but opaque — unreadable in queries, hard to extend, confusing in audit logs. Enum-style TEXT is self-documenting.

---

### `audit_logs`

| Column | Type | Constraints |
|---|---|---|
| id | UUID | PRIMARY KEY DEFAULT gen_random_uuid() |
| document_id | UUID | REFERENCES documents(id) |
| user_id | UUID | REFERENCES users(id) |
| action | TEXT | NOT NULL |
| metadata | JSONB | |
| ip_address | INET | |
| created_at | TIMESTAMPTZ | NOT NULL DEFAULT now() |

**Actions:** `DOCUMENT_CREATED`, `DOCUMENT_SHARED`, `PERMISSION_REVOKED`, `DOCUMENT_DELETED`, `PERMISSION_CHANGED`, `DOCUMENT_EXPORTED`

This is *not* the same as `document_events`. `audit_logs` captures business-level actions. `document_events` captures character-level edit operations. They serve different masters — compliance vs. OT engine.

---

## 4. Indexes

### `users`
```
UNIQUE INDEX  users_email_idx          ON users(email)
INDEX         users_created_at_idx     ON users(created_at)
```

### `documents`
```
INDEX         documents_owner_id_idx   ON documents(owner_id)
INDEX         documents_updated_at_idx ON documents(updated_at DESC)
INDEX         documents_deleted_at_idx ON documents(deleted_at)
              WHERE deleted_at IS NULL  ← partial index, excludes deleted docs
```

The partial index on `deleted_at IS NULL` means "list active documents" never touches deleted rows — the index is smaller and faster.

### `document_events` ← most important
```
UNIQUE INDEX  events_doc_seq_idx       ON document_events(document_id, sequence_number)
INDEX         events_doc_created_idx   ON document_events(document_id, created_at DESC)
INDEX         events_doc_user_idx      ON document_events(document_id, user_id)
INDEX         events_idempotency_idx   ON document_events(document_id, idempotency_key)
INDEX         events_parent_idx        ON document_events(parent_event_id)
              WHERE parent_event_id IS NOT NULL  ← partial, only UNDO/REDO have parents
```

The composite `(document_id, sequence_number)` index is the load path. Every document open does a range scan on a sorted B-tree — this is the hottest query in the system.

### `document_snapshots`
```
INDEX  snapshots_doc_seq_idx           ON document_snapshots(document_id, sequence_number DESC)
```
Used to find the latest snapshot: `ORDER BY sequence_number DESC LIMIT 1`

### `document_permissions`
```
UNIQUE INDEX  perms_doc_user_idx       ON document_permissions(document_id, user_id)
INDEX         perms_user_idx           ON document_permissions(user_id)
```
The `user_id` index supports "list all documents this user has access to."

### `audit_logs`
```
INDEX  audit_doc_created_idx           ON audit_logs(document_id, created_at DESC)
INDEX  audit_user_created_idx          ON audit_logs(user_id, created_at DESC)
```

---

## 5. Critical Query Patterns

### Q1. Load a document (hot path — called on every document open)
```sql
-- Step 1: get snapshot pointer
SELECT current_snapshot_id FROM documents WHERE id = $doc_id;

-- Step 2: fetch snapshot
SELECT content, sequence_number FROM document_snapshots WHERE id = $snapshot_id;

-- Step 3: fetch delta events after snapshot
SELECT * FROM document_events
WHERE document_id = $doc_id
  AND sequence_number > $snapshot_seq
ORDER BY sequence_number ASC;
```
Max rows in step 3: capped at ~100 if snapshotting every 100 events.

### Q2. Check permission before every operation
```sql
SELECT role FROM document_permissions
WHERE document_id = $doc_id AND user_id = $user_id;
```
Hits `perms_doc_user_idx` (unique — single row lookup).
Runs on *every WebSocket operation* → cache this in Redis with a 30s TTL.

### Q3. List user's documents
```sql
SELECT d.* FROM documents d
JOIN document_permissions dp ON d.id = dp.document_id
WHERE dp.user_id = $user_id
  AND d.deleted_at IS NULL
ORDER BY d.updated_at DESC
LIMIT 20;
```

### Q4. Undo — find user's last reversible operation
```sql
SELECT * FROM document_events
WHERE document_id = $doc_id
  AND user_id = $user_id
  AND operation_type NOT IN ('UNDO', 'REDO')
ORDER BY sequence_number DESC
LIMIT 1;
```

### Q5. Version history (paginated)
```sql
SELECT de.*, u.name, u.avatar_url
FROM document_events de
JOIN users u ON de.user_id = u.id
WHERE de.document_id = $doc_id
ORDER BY de.sequence_number DESC
LIMIT 50 OFFSET $cursor;
```

### Q6. Snapshot trigger check (background job)
```sql
SELECT MAX(sequence_number) FROM document_events
WHERE document_id = $doc_id;
```
Compare against snapshot's `sequence_number`. If delta > 100, trigger snapshot creation.

---

## 6. Partitioning Strategy

### Why partitioning?

`document_events` is the only unbounded table. At 3.6 GB/day, this table hits hundreds of GB within a year. All other tables grow proportionally to users or documents — manageable.

### Strategy: Range partitioning on `created_at`

Partition `document_events` by month:

```
document_events              ← parent table
├── document_events_2026_01  ← January 2026
├── document_events_2026_02  ← February 2026
├── document_events_2026_03  ← March 2026
└── ...
```

**Why range over hash?**
- Range on time maps perfectly to access patterns: recent events are hot, old events are cold
- Dropping old partitions is instant (`DROP TABLE`, not `DELETE`) — critical for data retention policies
- Postgres prunes irrelevant partitions automatically on time-bounded queries
- Hash partitioning distributes evenly but doesn't help with time-based queries or archival

**Partition management:**
- Create next month's partition in advance via a cron job
- After retention period (e.g., 90 days), detach old partitions and archive to cold storage (S3)
- Detaching doesn't delete — data is preserved but off the hot query path

**Tradeoff:** Queries spanning partition boundaries (full document history older than one month) are slightly slower. Acceptable — version history is paginated and rarely accessed.

### `audit_logs`: Same strategy
Monthly range partitions. Compliance teams query by date range, which aligns perfectly.

### Everything else: No partitioning (yet)
`documents`, `users`, `document_permissions`, `document_snapshots` — bounded by user/document count. No partitioning until you have clear evidence of a problem.

---

## 7. What Lives in Redis (Not Postgres)

| Data | Storage | TTL | Why |
|---|---|---|---|
| User presence per document | Redis Hash | 30s (refreshed on heartbeat) | Ephemeral — lost on restart is acceptable |
| Cursor positions | Redis Hash | 10s | Sub-second staleness is fine; DB is overkill |
| Permission cache | Redis String | 30s | Avoid DB hit on every WebSocket op |
| Session / JWT blacklist | Redis Set | Token expiry | Fast lookup, ephemeral |
| Snapshot trigger counter | Redis Counter | N/A | Increment on each op, trigger snapshot at 100 |

**The rule:** If losing this data on a Redis restart is acceptable → Redis. If losing it is a bug → Postgres.

---

## 8. Tradeoffs

### UUID vs. BIGSERIAL for primary keys

| | UUID | BIGSERIAL |
|---|---|---|
| Sortable | No (random) | Yes |
| Index fragmentation | High (random inserts fragment B-tree) | Low (sequential inserts) |
| Distributed ID gen | No coordination needed | Requires single sequence |
| Readability | Poor | Good |
| **Verdict** | Use for cross-service entity IDs | Use for `sequence_number` within a document |

The `sequence_number` on `document_events` is a `BIGINT` — sequential, per-document, generated by the application (with DB-level uniqueness enforcement). This is intentional: it must be sequential for OT to work correctly.

### JSONB vs. separate columns for operation_payload

- **JSONB:** Flexible, schema-less, supports GIN indexing, easy to evolve. No FK constraints on fields inside JSON, no column-level statistics for the query planner.
- **Separate columns:** Rigid, requires migrations for every new op type, but gives full Postgres query power.
- **Decision:** JSONB. The operation schema will evolve as new formatting types are added. We filter by `document_id` and `sequence_number`, not by payload content.

### Soft delete vs. hard delete

Soft delete means you never need to CASCADE DELETE through events, snapshots, and audit logs. Hard deletes in an event-sourced system create orphaned event records or require cascades that are dangerous to run in production under load.

---

## 9. Interview Discussion Points

**"Why not store the current document content directly in the `documents` table?"**
Content is derived from events. Storing it separately creates two sources of truth that can diverge. In event sourcing, the event log *is* the truth. The snapshot is a read optimization, not a second source of truth — which is why snapshots store their `sequence_number`.

**"How do you guarantee sequence_number uniqueness under concurrent writes?"**
The `UNIQUE(document_id, sequence_number)` constraint enforces this at the DB level. The application uses `SELECT MAX(sequence_number) + 1` inside a transaction with serializable isolation or `FOR UPDATE` row locking. If two concurrent writes collide, one gets a unique constraint violation and retries.

**"What happens to the events table at scale?"**
Three levers: (1) Snapshotting limits how many events you need to read on load. (2) Monthly range partitioning limits index size on the hot partition. (3) Old partitions get archived to cold storage, keeping the active DB footprint small.

**"Why UUID for document/user IDs but BIGINT for sequence numbers?"**
UUIDs are safe for IDs that cross service boundaries — no coordination, no collisions. Sequence numbers are internal to a single document and must be monotonically increasing for OT to work. UUIDs are random — using one as a sequence number would break conflict resolution entirely.

**"How would you query all changes a specific user made across all documents?"**
`document_events` indexed on `(document_id, user_id)`. For cross-document queries you'd add an index on just `user_id`. Currently not a core requirement, so deferred (YAGNI).

**"How do you handle schema migrations on a live system?"**
Expand-contract pattern: (1) Add the new column as nullable. (2) Backfill existing rows. (3) Add NOT NULL constraint. (4) Remove old column in a later deploy. Never add a NOT NULL column without a default in a single migration — it locks the table and is risky under load.
