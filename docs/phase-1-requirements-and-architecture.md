# Phase 1: Requirements, Architecture & System Design

---

## 1. Goal

Establish the foundational blueprint before writing a single line of code. Every architectural decision made here cascades downstream — getting this wrong means expensive rewrites later. This phase answers: *what are we building, for whom, at what scale, and why does each choice exist?*

---

## 2. Functional Requirements

**Core (Must Have)**
- Users can create, read, update, and delete documents
- Multiple users can edit the same document simultaneously in real-time
- Changes from one user appear on all other connected users' screens with low latency
- Cursor positions and selections of other users are visible (presence indicators)
- Users can see who else is currently viewing/editing a document
- Full version history — every change is recorded
- Users can undo/redo their own changes
- Document owners can share documents and assign permissions (view/comment/edit)
- Audit log of all document-level actions

**Secondary (Should Have)**
- Snapshotting to avoid replaying thousands of events on document load
- Offline support with conflict resolution on reconnect
- Document search

---

## 3. Non-Functional Requirements

| Concern | Target |
|---|---|
| Latency | < 100ms for collaborative edits to propagate to peers |
| Availability | 99.9% uptime (3 nines — allows ~8.7hrs/year downtime) |
| Consistency | Eventual consistency for edits; strong consistency for permissions |
| Concurrency | Support 100+ simultaneous editors per document |
| Scalability | Horizontal scaling of WebSocket servers |
| Durability | Zero event loss — all operations persisted before acknowledgment |
| Security | AuthN/AuthZ on every operation, including WebSocket messages |
| Observability | Distributed tracing, metrics, structured logs |

---

## 4. Capacity Estimation

**Assumptions**
- 100,000 daily active users (DAU)
- Average user edits 3 documents/day
- Average editing session: 20 minutes
- Peak concurrent users: ~10% of DAU = 10,000 concurrent WebSocket connections
- Each collaborative operation (op): ~200 bytes
- Users produce ~5 ops/second while actively typing
- Average document: 50,000 characters

**Write throughput (peak)**
- 10,000 concurrent users × 5 ops/sec = **50,000 ops/sec** at peak
- Each op = 200 bytes → **10 MB/s write throughput** to Redis and PostgreSQL

**Storage (events)**
- 100,000 users × 3 docs × 20 min × 5 ops/sec × 200 bytes
- ≈ **3.6 GB/day** in raw event storage
- With 90-day retention: ~**324 GB** — manageable on a single PostgreSQL instance initially

**Snapshot strategy impact**
- Without snapshots: loading a doc = replaying potentially 10,000+ events
- With snapshots every 100 ops: max replay = 100 events → **100x load time improvement**

**WebSocket connections**
- 10,000 concurrent connections — a single server handles ~10-50k WebSockets comfortably
- At scale, you need multiple WebSocket server instances → introduces the **cross-server broadcast problem** (solved by Redis Pub/Sub)

---

## 5. High-Level Architecture

```
┌─────────────────────────────────────────────────────────┐
│                        Clients                          │
│              React + TypeScript (Browser)               │
└──────────────────────┬──────────────────────────────────┘
                       │ HTTPS / WSS
                       ▼
┌─────────────────────────────────────────────────────────┐
│                    Load Balancer                         │
│         (sticky sessions for WebSocket affinity)        │
└──────┬───────────────────────────────────┬──────────────┘
       │                                   │
       ▼                                   ▼
┌─────────────┐                   ┌─────────────┐
│  API Server │                   │  WS Server  │  ← multiple instances
│ (REST/HTTP) │                   │  (FastAPI)  │
└──────┬──────┘                   └──────┬──────┘
       │                                 │
       │         ┌───────────────────────┘
       │         │   Redis Pub/Sub (broadcast ops across WS instances)
       │         │   Redis (presence, sessions, cursors)
       ▼         ▼
┌─────────────────────┐
│   FastAPI App       │
│  (Business Logic)   │
│  - OT/CRDT Engine   │
│  - Event Sourcing   │
│  - Permission Svc   │
└──────────┬──────────┘
           │
    ┌──────┴──────┐
    ▼             ▼
┌────────┐   ┌────────┐
│Postgres│   │ Redis  │
│(Events,│   │(Cache, │
│Snapshots   │Pub/Sub,│
│,Docs)  │   │Presence│
└────────┘   └────────┘
```

**Why two separate server types?**
REST servers are stateless and easy to scale. WebSocket servers are stateful (they hold open connections). Separating them lets you scale each independently and reason about them differently.

---

## 6. Core Entities

**User**
- id, email, name, avatar_url, created_at
- Represents an authenticated actor in the system

**Document**
- id, title, owner_id, created_at, updated_at, current_snapshot_id
- The top-level container. Does *not* store content directly — content is derived from events

**DocumentEvent** (the heart of event sourcing)
- id, document_id, user_id, sequence_number, operation_type, operation_payload (JSONB), timestamp, parent_event_id
- Every keystroke, deletion, formatting change is an event. The document's current state = applying all events in sequence
- `sequence_number` is critical — it's how you detect and resolve conflicts

**Snapshot**
- id, document_id, content (JSONB), event_sequence_number, created_at
- A materialized checkpoint of document state at a specific event number
- Prevents replaying all history on every load

**DocumentPermission**
- id, document_id, user_id, role (OWNER/EDITOR/COMMENTER/VIEWER), granted_by, granted_at

**PresenceRecord** (Redis, not Postgres)
- document_id → set of { user_id, cursor_position, selection, last_seen, color }
- TTL-based — automatically expires when user disconnects or goes idle

**AuditLog**
- id, document_id, user_id, action, metadata (JSONB), timestamp
- Separate from DocumentEvents — records *who did what* at the business level, not character-level

---

## 7. Data Flow

### A. User Opens a Document
1. Client calls `GET /api/documents/{id}` — server validates permissions
2. Server fetches latest **snapshot** from Postgres
3. Server fetches all **events after** that snapshot's sequence number
4. Server returns snapshot + delta events to client
5. Client reconstructs current document state locally
6. Client opens a **WebSocket connection** to WS server, joining the document's "room"
7. Server registers user in Redis presence set with TTL

### B. User Makes an Edit
1. Client generates an **Operation** (e.g., insert "a" at position 42) with a client-assigned sequence number
2. Client sends op over WebSocket to WS server
3. WS server receives op → passes to **OT/CRDT Engine** for conflict resolution
4. Engine produces a **transformed operation** (if concurrent edits occurred)
5. Transformed op is **persisted to Postgres** (DocumentEvent) — this is the source of truth
6. Transformed op is **published to Redis Pub/Sub** on the document's channel
7. All WS servers subscribed to that channel receive the op
8. Each WS server broadcasts the op to all connected clients for that document
9. Server sends **acknowledgment** back to originating client with server-assigned sequence number
10. Client applies the server-confirmed op and reconciles its local state

### C. Cursor/Presence Update
- Client sends cursor position over WebSocket (ephemeral — not persisted to Postgres)
- WS server updates Redis presence hash with TTL refresh
- WS server publishes cursor update to Redis Pub/Sub
- All peers receive cursor update and render remote cursor

### D. Undo/Redo
- Client requests undo → server finds the user's last operation on the document
- Server generates an **inverse operation** and applies it as a *new* event (undo doesn't delete history)
- Undo is append-only. History is immutable.

---

## 8. API Requirements

### REST Endpoints

| Method | Path | Purpose |
|---|---|---|
| POST | /api/auth/register | User registration |
| POST | /api/auth/login | Login, returns JWT |
| GET | /api/documents | List user's documents |
| POST | /api/documents | Create new document |
| GET | /api/documents/{id} | Load document (snapshot + delta) |
| PUT | /api/documents/{id}/title | Rename document |
| DELETE | /api/documents/{id} | Delete document |
| GET | /api/documents/{id}/history | Paginated version history |
| POST | /api/documents/{id}/permissions | Share document |
| GET | /api/documents/{id}/permissions | List permissions |
| DELETE | /api/documents/{id}/permissions/{userId} | Revoke access |
| GET | /api/documents/{id}/audit | Audit log |

### WebSocket Messages (client → server)

| Type | Payload | Purpose |
|---|---|---|
| `JOIN` | document_id | Join document room, receive current presence |
| `OPERATION` | op_type, payload, client_seq | Submit an edit operation |
| `CURSOR_UPDATE` | position, selection | Broadcast cursor position |
| `UNDO` | — | Request undo of last user op |
| `REDO` | — | Request redo |
| `LEAVE` | — | Graceful disconnect |

### WebSocket Messages (server → client)

| Type | Payload | Purpose |
|---|---|---|
| `OPERATION_ACK` | server_seq, transformed_op | Confirm op, provide server sequence |
| `REMOTE_OPERATION` | user_id, op, server_seq | Broadcast peer's edit |
| `CURSOR_UPDATE` | user_id, position, selection, color | Peer cursor moved |
| `PRESENCE_JOIN` | user_id, name, color | User joined document |
| `PRESENCE_LEAVE` | user_id | User left document |
| `ERROR` | code, message | Auth failure, permission denied, etc. |

---

## 9. Event Requirements

**Events flowing through Redis Pub/Sub** (channel per document: `doc:{document_id}`)

| Event | Producer | Consumers |
|---|---|---|
| `op.applied` | WS Server | All WS Servers → broadcast to clients |
| `cursor.updated` | WS Server | All WS Servers → broadcast to clients |
| `presence.joined` | WS Server | All WS Servers → broadcast to clients |
| `presence.left` | WS Server | All WS Servers → broadcast to clients |

**Events persisted to Postgres** (append-only, never updated)

| Event | Trigger |
|---|---|
| `INSERT` | Character(s) inserted |
| `DELETE` | Character(s) deleted |
| `FORMAT` | Bold, italic, heading applied |
| `UNDO` | User's inverse operation |
| `REDO` | Re-application of undone op |
| `SNAPSHOT_CREATED` | Background job materializes state |

---

## 10. Tradeoffs

**Event Sourcing vs. Last-Write-Wins**
- Event sourcing gives you free version history, undo/redo, audit logs, and conflict resolution. Cost: more complex reads (requires reconstruction), more storage.
- Last-write-wins is simple but silently drops concurrent edits — unacceptable for a collaborative editor.

**OT vs. CRDT for conflict resolution**
- OT (Operational Transformation) — Google Docs' approach. Requires a central server to serialize operations. Simpler to reason about, fits our architecture.
- CRDT (Conflict-free Replicated Data Types) — Figma/Notion's newer approach. Allows true peer-to-peer, no central authority needed. More complex to implement, but better for offline-first.
- **Decision:** OT for this system. It fits the centralized server model and is easier to explain in an interview.

**Sticky sessions on the load balancer**
- WebSockets require the same server for the life of the connection. Sticky sessions (by cookie or IP hash) ensure this.
- Downside: if a server dies, all its connections drop and clients must reconnect. Mitigated by client-side reconnect logic.

---

## 11. Failure Scenarios

| Scenario | Impact | Mitigation |
|---|---|---|
| WS server crashes | All connected clients disconnect | Client auto-reconnect with exponential backoff; stateless design means any server can resume |
| Redis goes down | Cross-server broadcast fails; presence lost | Fallback: ops still persisted to Postgres; presence degrades gracefully |
| Postgres write fails | Op cannot be persisted | Return error to client; client retries; never acknowledge an op that wasn't persisted |
| Network partition | Client sends op, never gets ACK | Client queues ops locally, retries on reconnect with deduplication via idempotency keys |
| Conflicting concurrent ops | Document corruption | OT engine transforms ops before persistence — this is the core algorithmic safeguard |

---

## 12. Interview Questions This Phase Addresses

- *"How do you handle two users typing at the same position simultaneously?"* → OT engine, sequence numbers, server as serialization point
- *"How does your system scale WebSocket connections horizontally?"* → Redis Pub/Sub as the cross-server message bus
- *"What happens if a user loses their network connection mid-edit?"* → Client queues ops, reconnects, server deduplicates via idempotency keys
- *"Why event sourcing over a simple document table?"* → Free audit log, version history, undo/redo, conflict resolution foundation
- *"How do you handle the cold-start problem of replaying all events?"* → Snapshotting — load latest snapshot + delta, not full history
- *"What consistency model does your system use?"* → Eventual consistency for edits (propagated async), strong consistency for permissions (synchronous DB check)
- *"How do you prevent a malicious user from sending operations to a document they don't have access to?"* → JWT validated on HTTP upgrade handshake + permission check on every WebSocket operation

---

## Stack

| Layer | Technology |
|---|---|
| Backend | Python FastAPI (async) |
| Database | PostgreSQL |
| Cache / Messaging | Redis (Pub/Sub + presence) |
| Frontend | React + TypeScript |
| Infrastructure | Docker, Render/Railway/Fly.io |
