# Phase 4: Event Sourcing Architecture

---

## 1. Goal

Event sourcing is the architectural backbone of Docify. Instead of storing the current state of a document, we store every change that ever happened to it — as an immutable, append-only log of events. The document's current state is always derived by replaying that log. This phase designs the event model, the mechanics of snapshotting, replay, consistency guarantees, storage growth management, and recovery strategies.

This is the phase that makes version history, undo/redo, audit logs, and conflict resolution all fall out naturally — not as features bolted on, but as inherent properties of the architecture.

---

## 2. What Event Sourcing Actually Means Here

### The traditional approach (what we are NOT doing)

```
documents table:
┌─────────────────────────────────────────────────┐
│ id  │ title    │ content          │ updated_at   │
├─────────────────────────────────────────────────┤
│ 1   │ My Doc   │ "Hello World"    │ 10:31:00     │
└─────────────────────────────────────────────────┘

User types " Goodbye":
UPDATE documents SET content = "Hello World Goodbye", updated_at = now()

Previous state: gone forever.
```

### The event sourcing approach (what we ARE doing)

```
document_events table:
┌─────┬──────┬─────────┬───────────────────────────────────────┐
│ seq │ user │ type    │ payload                               │
├─────┼──────┼─────────┼───────────────────────────────────────┤
│  1  │ Alice│ INSERT  │ { position: 0, chars: "Hello" }       │
│  2  │ Alice│ INSERT  │ { position: 5, chars: " World" }      │
│  3  │ Bob  │ INSERT  │ { position: 11, chars: " Goodbye" }   │
└─────┴──────┴─────────┴───────────────────────────────────────┘

Current state  = apply event 1 + event 2 + event 3
Previous state = apply event 1 + event 2
State at any T = apply events 1..N where N is the seq at time T
```

The log is the database. Current state is a derived view.

---

## 3. The Event Model

### Event anatomy

```
DocumentEvent:
┌─────────────────────────────────────────────────────────────┐
│ IDENTITY                                                     │
│   id               UUID — globally unique event identifier  │
│   document_id      UUID — which document this belongs to    │
│   sequence_number  BIGINT — position in the document's log  │
│                                                             │
│ AUTHORSHIP                                                   │
│   user_id          UUID — who triggered this event          │
│   client_seq       BIGINT — client's local sequence number  │
│   idempotency_key  TEXT — safe retry identifier             │
│                                                             │
│ CONTENT                                                      │
│   operation_type   TEXT — what kind of change               │
│   operation_payload JSONB — the change itself               │
│                                                             │
│ LINEAGE                                                      │
│   parent_event_id  UUID — for UNDO/REDO chains              │
│                                                             │
│ METADATA                                                     │
│   created_at       TIMESTAMPTZ — when it was persisted      │
└─────────────────────────────────────────────────────────────┘
```

### Operation types and their payloads

**INSERT** — characters typed or pasted
```json
{
  "operation_type": "INSERT",
  "operation_payload": {
    "position": 42,
    "chars": "Hello",
    "attributes": { "bold": true }
  }
}
```

**DELETE** — characters removed
```json
{
  "operation_type": "DELETE",
  "operation_payload": {
    "position": 42,
    "length": 5
  }
}
```

**FORMAT** — rich text attribute applied
```json
{
  "operation_type": "FORMAT",
  "operation_payload": {
    "position": 10,
    "length": 20,
    "attributes": { "bold": true, "color": "#FF0000" }
  }
}
```

**UNDO** — inverse of a previous user operation
```json
{
  "operation_type": "UNDO",
  "operation_payload": {
    "inverse_of_seq": 37,
    "inverse_operation": {
      "type": "DELETE",
      "position": 42,
      "length": 5
    }
  }
}
```

**REDO** — re-application of an undone operation
```json
{
  "operation_type": "REDO",
  "operation_payload": {
    "redo_of_seq": 38,
    "operation": {
      "type": "INSERT",
      "position": 42,
      "chars": "Hello",
      "attributes": {}
    }
  }
}
```

**SNAPSHOT_CHECKPOINT** — system marker when a snapshot is created
```json
{
  "operation_type": "SNAPSHOT_CHECKPOINT",
  "operation_payload": {
    "snapshot_id": "uuid-of-snapshot",
    "reason": "auto"
  }
}
```

### The Quill Delta format

All content operations use the Quill Delta specification. A Delta is a list of `retain`, `insert`, `delete` operations describing a transformation from one document state to another.

```json
Delta (INSERT "bold hello" at position 10):
{
  "ops": [
    { "retain": 10 },
    { "insert": "bold hello", "attributes": { "bold": true } }
  ]
}
```

**Why Delta?** It is composable (`delta_A.compose(delta_B)` = one combined delta), invertible (every delta has an inverse for undo), and transformable (the foundation of OT). Using a standard format means the OT engine, snapshot format, and client all speak the same language.

---

## 4. The Event Log as Total Order

Every event has a globally unique, monotonically increasing sequence number within a document. This is the total order.

```
doc:abc123 event log:
seq 1  → Alice: INSERT "H" at 0
seq 2  → Alice: INSERT "e" at 1
seq 3  → Bob:   INSERT "!" at 1   ← concurrent with seq 2; server serialized it
seq 4  → Alice: INSERT "l" at 2   ← Alice's OT engine transformed this after seeing seq 3
seq 5  → Alice: INSERT "l" at 3
seq 6  → Alice: INSERT "o" at 4
```

The server is the serialization authority. Clients propose; the server orders.

### Sequence number generation

**Naive approach (wrong under concurrency):**
```sql
SELECT MAX(sequence_number) + 1 FROM document_events WHERE document_id = $id
```
Two concurrent writers can both read MAX=100 and both try to insert seq 101. One wins (unique constraint), one fails and retries. This causes unnecessary contention.

**Correct approach: Redis atomic counter**
```
Redis: INCR doc:seq:{document_id}  → returns 101 atomically
App:   INSERT event with sequence_number = 101
Postgres: UNIQUE(document_id, sequence_number) acts as safety net
```

Redis `INCR` is atomic and single-threaded within Redis — no collisions possible across any number of WS instances. The Postgres unique constraint is the final guard.

---

## 5. Snapshotting

### The problem snapshotting solves

```
Without snapshots — loading a busy document:
  SELECT * FROM document_events WHERE document_id = 'abc123' ORDER BY sequence_number
  → 50,000 rows returned
  → apply 50,000 ops sequentially
  → load time: several seconds. Unacceptable.

With snapshots (every 100 events):
  Latest snapshot at seq 49,900  → read 1 row (materialized state)
  Delta events: seq 49,901–50,000 → apply 100 ops
  → load time: milliseconds.
```

### What a snapshot contains

```json
{
  "id": "snap-uuid",
  "document_id": "abc123",
  "sequence_number": 49900,
  "content": {
    "ops": [
      { "insert": "Hello World\n" },
      { "insert": "Chapter 1\n", "attributes": { "header": 1 } }
    ]
  },
  "created_at": "2026-06-16T10:00:00Z",
  "created_by": null
}
```

`sequence_number` is the contract: this snapshot reflects all events up to and including seq 49,900.

### Snapshot triggers

```
1. EVENT COUNT TRIGGER (primary)
   Every 100 events beyond the last snapshot → create new snapshot
   Tracked by: Redis INCR doc:events_since_snap:{doc_id}
               Reset to 0 after snapshot created

2. TIME TRIGGER (secondary)
   Activity in last 24h but no new snapshot → create snapshot
   Prevents slow documents (< 100 events/day) from never snapshotting

3. MANUAL TRIGGER
   User saves a named checkpoint
   created_by = user_id (not null)
```

### The snapshot creation process

```
1. Acquire distributed lock: Redis SET lock:snap:{doc_id} NX EX 30
   → prevents two workers creating simultaneous snapshots for the same document

2. Read latest snapshot:
   SELECT * FROM document_snapshots
   WHERE document_id = $id
   ORDER BY sequence_number DESC LIMIT 1

3. Read all events since that snapshot:
   SELECT * FROM document_events
   WHERE document_id = $id
     AND sequence_number > $last_snap_seq
   ORDER BY sequence_number ASC

4. Apply events to snapshot content via OT Delta compose engine
   → produces new_content (materialized document state)

5. Persist new snapshot (transaction):
   INSERT INTO document_snapshots (document_id, content, sequence_number, ...)
   UPDATE documents SET current_snapshot_id = new_snap_id

6. Reset Redis counter: SET doc:events_since_snap:{doc_id} 0

7. Release lock: DEL lock:snap:{doc_id}
```

**Why the distributed lock?** Without it, two WS instances both noticing the counter hit 100 simultaneously would create two identical snapshots and race on updating `documents.current_snapshot_id`.

### Snapshot consistency guarantee

A snapshot at `sequence_number = N` means: the state of the document after applying all events with sequence_number ≤ N, before applying N+1.

```
To reconstruct state at any point T:
  1. Find latest snapshot with sequence_number ≤ T
  2. Apply all events with sequence_number > snapshot.seq AND ≤ T
  3. Result = exact document state at point T
```

This is how version history works. Seeking to any historical point is always: one snapshot read + bounded delta replay.

---

## 6. Event Replay

### When replay happens

| Scenario | Replay scope |
|---|---|
| Document load | Events since latest snapshot (~100 max) |
| Version history seek | Events from nearest snapshot to target sequence |
| New snapshot creation | Events since previous snapshot |
| Disaster recovery | All events from the beginning (or oldest surviving snapshot) |
| Read model rebuild | All events, all documents |

### The replay algorithm

```
FUNCTION reconstruct_state(document_id, up_to_sequence):

  1. Find base snapshot:
     snapshot = SELECT * FROM document_snapshots
                WHERE document_id = $id
                  AND sequence_number <= $up_to_sequence
                ORDER BY sequence_number DESC LIMIT 1

     If no snapshot:
       state    = EMPTY_DOCUMENT
       from_seq = 0
     Else:
       state    = snapshot.content
       from_seq = snapshot.sequence_number

  2. Fetch delta events:
     events = SELECT * FROM document_events
              WHERE document_id = $id
                AND sequence_number > $from_seq
                AND sequence_number <= $up_to_sequence
              ORDER BY sequence_number ASC

  3. Apply each event:
     FOR event IN events:
       state = apply_operation(state, event.operation_payload)

  4. RETURN state
```

`apply_operation` is a pure function — same inputs always produce same output. Replay is deterministic.

### Replay performance

```
Without snapshots: 50,000 events → ~50ms application logic + seconds of DB reads
With snapshots:       100 events → ~0.1ms application logic + milliseconds of DB reads

Ratio: ~1000x faster document load
```

---

## 7. Consistency Model

### Strong vs. eventual — the split

```
STRONG CONSISTENCY required:
├── document_permissions  ← revocations must be immediate
├── sequence_number assignment ← two concurrent ops cannot get same seq
└── snapshot creation ← must reflect accurate event state

EVENTUAL CONSISTENCY acceptable:
├── cursor positions ← 100ms stale is imperceptible
├── presence indicators ← 1s stale is fine
└── snapshot availability ← document still loads without latest snapshot
```

### Sequence number consistency under concurrency

Alice and Bob hit different WS instances simultaneously:

```
Instance A (Alice's op) → Redis INCR doc:seq:abc123 → 101 → persist → publish
Instance B (Bob's op)   → Redis INCR doc:seq:abc123 → 102 → persist → publish
                                  ↑
                           Redis atomic INCR guarantees strict ordering
                           regardless of which instance gets there first
```

### Read-your-writes consistency

When Alice receives `OPERATION_ACK` with `server_seq = 101`:
1. ACK is only sent after Postgres INSERT succeeds
2. INSERT is synchronous — row visible to all readers immediately after commit
3. Document loads query Postgres directly (no read replica lag on hot path)

Alice is guaranteed her op is visible on any subsequent document load.

---

## 8. Storage Growth Management

### Growth model

```
Unbounded:
├── document_events  ← grows with every keystroke, forever
└── audit_logs       ← grows with every user action, forever

Bounded:
├── documents            ← by document count
├── document_snapshots   ← ~1 per 100 events
├── document_permissions ← by (documents × users)
└── users                ← by user count
```

### Storage tiering

```
HOT TIER (PostgreSQL, SSD)
  Events from last 90 days + all snapshots + recent audit logs
  Estimated: ~324 GB at 3.6 GB/day × 90 days

WARM TIER (PostgreSQL, cheaper storage or detached partitions)
  Events 90–365 days old + older audit logs
  Estimated: ~1 TB

COLD TIER (S3 / object storage)
  Events older than 1 year (Parquet, Snappy compressed)
  Cost: ~$20/TB/month vs. ~$200/TB/month for SSD
```

### Partition archival process

```
Monthly cron job:

1. Identify partitions older than 90 days

2. Export to S3:
   COPY document_events_2026_01 TO 's3://docify-archive/events/2026-01/'
   FORMAT parquet, COMPRESSION snappy

3. Verify export (row count + checksum)

4. Detach partition:
   ALTER TABLE document_events DETACH PARTITION document_events_2026_01

5. After 30-day grace period: DROP the detached partition
```

The 30-day grace period allows recovery if the archival export is later found to be corrupt.

### Snapshot pruning (compaction)

```
KEEP (always):
├── Latest snapshot per document (required for load)
├── One snapshot per day for last 30 days
└── One snapshot per week for 30–365 days

PRUNE:
├── Intermediate snapshots within a day (only latest per day survives)
└── Snapshots older than 1 year with weekly equivalents available
```

Reduces snapshot storage by ~90% while preserving meaningful historical resolution.

### Event compaction (archival optimization)

For events older than the version history retention window:

```
Original (500 events representing character-by-character typing):
  seq 1–500: INSERT "H", INSERT "e", INSERT "l" ... (500 ops)

Compacted (1 event representing the result):
  seq 1-500: COMPACTED { "content": "Hello... [paragraph]", "range": "1-500" }
```

**When:** Only events older than 1 year, beyond character-level undo/redo relevance.
**Tradeoff:** Character-level undo is no longer possible for compacted events. Acceptable for archival.

---

## 9. Recovery Strategies

### Scenario 1: Postgres failover with replication lag

```
Before failure:
  Primary: events seq 1–10,000 (committed)
  Replica: events seq 1–9,995  (5 events behind)

After replica promotion:
  New primary has MAX seq = 9,995
  Clients have last_confirmed_server_seq = 10,000

Recovery:
  1. Server sends GAP_DETECTED to affected clients
  2. Clients discard local state for seq 9,996–10,000
  3. Clients re-submit those ops from pending buffer (idempotency keys prevent duplicates)
  4. Ops re-assigned new sequence numbers 10,001–10,005

Prevention:
  synchronous_commit = on for document_events table
  Primary waits for replica ACK before ACKing app write
  Cost: ~1-2ms extra write latency. Worth it for zero data loss.
```

### Scenario 2: Snapshot corruption

```
Detection: JSON parse error or checksum mismatch on snapshot load

Recovery:
  1. Mark snapshot invalid: UPDATE document_snapshots SET valid = false WHERE id = $id
  2. Fall back to previous valid snapshot
  3. Replay events forward from there
  4. Schedule async re-creation of the corrupt snapshot

Prevention:
  Write checksum of content JSONB alongside snapshot
  Verify checksum on every read
  Store snapshots in Postgres + S3 backup
```

### Scenario 3: Gap in sequence numbers

```
Events: seq 1, 2, 3, 4, [MISSING 5], 6, 7, 8

Detection: Gap detector job scanning for (seq[n+1] != seq[n] + 1)

Recovery:
  Recent gap: clients re-submit from pending buffer
  Old gap:    permanent loss — create COMPENSATING event documenting the gap
              mark affected snapshots for re-verification
              alert operations team
```

### Scenario 4: Complete data loss

```
Recovery order of precedence:

1. Postgres synchronous replica  → near-zero data loss
2. PITR from WAL archives (S3)   → restore to any second in retention window
3. S3 partition archives          → events older than hot tier
4. Client pending buffers         → ops never ACKed, re-submitted on reconnect

RTO: < 1 hour  (PITR restore time)
RPO: < 5 seconds (synchronous replication lag)
```

---

## 10. Tradeoffs

### Advantages (what you get for free)

| Capability | How event sourcing delivers it |
|---|---|
| Version history | Replay to any sequence number |
| Undo/Redo | Inverse operations as new events |
| Audit log | Events are the audit log |
| Debugging | Replay the exact event sequence that caused a bug |
| Temporal queries | "What did this doc look like last Tuesday?" |
| Conflict resolution | Total order of events is the ground truth for OT |
| Analytics | Edits per user/document/hour from the event log |

### Disadvantages (what you pay)

| Cost | Mitigation |
|---|---|
| Complex reads (state must be reconstructed) | Snapshotting caps reconstruction cost |
| Storage growth | Partitioning, archival, compaction |
| No simple SELECT content FROM documents | Snapshot table as the queryable current state |
| Schema evolution painful (old events must stay replayable) | Event versioning + upcasting |

### Event schema evolution — the hidden complexity

If you change an INSERT event's payload shape in v2, the log now contains two formats. The replay engine must handle both.

```
Solution: Event upcasting

FUNCTION apply_operation(state, event):
  upcast_event = upcast_to_latest_version(event)
  return apply_v2_operation(state, upcast_event)

FUNCTION upcast_to_latest_version(event):
  if event.schema_version == 1:
    return migrate_v1_to_v2(event)
  return event
```

Every event carries a `schema_version`. Upcasters are pure functions. The log is never modified — upcasting happens at read time.

### CQRS as the natural complement

```
WRITE SIDE (Commands):
  Accepts operations → validates → persists events → publishes

READ SIDE (Queries):
  Consumes events → builds materialized views → serves reads

In Docify:
  Write: document_events  (append-only, optimized for sequential writes)
  Read:  document_snapshots (materialized view, optimized for full-document reads)
```

Reads are fast even though the source of truth is a log: the snapshot is a continuously updated materialized view, optimized for reads.

---

## 11. Interview Questions This Phase Addresses

**"Why event sourcing instead of storing current document content?"**
Event sourcing gives version history, undo/redo, audit logs, conflict resolution, and debugging as inherent architecture properties — not bolt-on features. In a collaborative editor, you need the event log for OT anyway. Event sourcing makes the log the source of truth rather than a secondary concern. The cost — read complexity and storage growth — is mitigated by snapshotting and partitioning.

**"How do you prevent the event log from becoming too large to query?"**
Three mechanisms: (1) Snapshotting — document loads only replay the last ~100 events, not full history. (2) Monthly range partitioning — only the current month is on hot storage, older partitions are archived to S3. (3) Event compaction for archival — character-level events older than retention window compacted into paragraph-level events.

**"How does snapshotting work and what does it guarantee?"**
A snapshot is a materialized copy of document state at a specific sequence number, created by composing all events since the last snapshot through the OT engine. A snapshot at seq N guarantees: it reflects the document after events 1 through N, before N+1. Loading is: read latest snapshot + apply events since. The `sequence_number` field is the contract.

**"What if a snapshot is corrupt?"**
Fall back to the previous valid snapshot, replay events forward, schedule async re-creation. A snapshot is a cache — its loss degrades performance but never causes data loss, because the authoritative event log is intact in Postgres.

**"How do you handle event schema evolution?"**
Event versioning with upcasting. Every event carries `schema_version`. At replay time, old events pass through upcasters — pure functions transforming old formats to the latest. The log is never modified. This is the expand-never-modify pattern for event schemas.

**"What consistency model does the event log provide?"**
Linearizability within a document: every event gets a globally unique, monotonically increasing sequence number via Redis atomic INCR. This is stronger than most distributed systems require, but necessary because OT correctness depends on total order.

**"How do you recover if the database loses recent events after failover?"**
Synchronous replication prevents this in the normal case. If it still occurs: clients detect a sequence gap (their `last_confirmed_server_seq` exceeds the new primary's MAX), re-submit ops from their pending buffer with idempotency keys, and the log is reconstructed from client state. The client buffer is the last line of defense.

**"Explain CQRS and how it applies here."**
CQRS separates writes (append events to log) from reads (query materialized snapshots). The write side is `document_events` — append-only, sequential writes. The read side is `document_snapshots` — a materialized view updated every 100 events by a background job. Reads are always fast (snapshot + tiny delta) even though the underlying model is a log. The separation also lets each side scale independently.
