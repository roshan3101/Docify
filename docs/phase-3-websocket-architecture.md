# Phase 3: WebSocket Architecture & Real-Time Engine

---

## 1. Goal

Design the real-time nervous system of Docify. The WebSocket layer is where the system's complexity lives — it must handle thousands of persistent connections, authenticate every message, broadcast operations across multiple server instances, and recover gracefully from failures. Getting this wrong means users see stale edits, lost cursors, or silent data corruption.

---

## 2. Why WebSockets Over Alternatives

| Protocol | Mechanism | Latency | Bi-directional | Best For |
|---|---|---|---|---|
| HTTP Polling | Client requests every N seconds | High | No | Simple notifications |
| HTTP Long Polling | Request held open until event | Medium | No | Low-frequency updates |
| Server-Sent Events (SSE) | Server pushes, one direction | Low | No | Feeds, dashboards |
| **WebSocket** | **Full-duplex persistent connection** | **Lowest** | **Yes** | **Collaborative editing** |

WebSockets are full-duplex — both sides can send at any time without a request-response cycle. For collaborative editing where edits flow in both directions continuously, there is no better choice. SSE would require a separate HTTP channel for client-to-server ops — two connections per user, more complexity, no benefit.

---

## 3. Connection Lifecycle

```
CLIENT                          FASTAPI WS SERVER                    REDIS
  │                                     │                               │
  │── HTTP GET /ws/documents/{id} ─────►│                               │
  │   (Upgrade: websocket)              │                               │
  │   (Authorization: Bearer <jwt>)     │                               │
  │                                     │── validate JWT                │
  │                                     │── check permission (DB/cache) │
  │                                     │                               │
  │◄── 101 Switching Protocols ─────────│                               │
  │                                     │                               │
  │── { type: "JOIN" } ────────────────►│                               │
  │                                     │── SUBSCRIBE doc:{id} ────────►│
  │                                     │── HSET presence:{id} ────────►│
  │◄── { type: "PRESENCE_STATE" } ──────│                               │
  │    (all current users + cursors)    │                               │
  │                                     │── PUBLISH presence.joined ───►│
  │                                     │                               │
  │   ┌─── ACTIVE EDITING PHASE ─────────────────────────────────────┐  │
  │   │                                                               │  │
  │──►│ { type: "OPERATION", payload, client_seq }                    │  │
  │   │──── transform op (OT engine) ──────────────────────────────── │  │
  │   │──── persist to Postgres ──────────────────────────────────────│  │
  │   │──── PUBLISH op.applied to doc:{id} ──────────────────────────►│  │
  │◄──│ { type: "OPERATION_ACK", server_seq, transformed_op }         │  │
  │   │                                                               │  │
  │──►│ { type: "CURSOR_UPDATE", position, selection }                │  │
  │   │──── PUBLISH cursor.updated to doc:{id} ──────────────────────►│  │
  │   │                                                               │  │
  │   └───────────────────────────────────────────────────────────────┘  │
  │                                     │                               │
  │── { type: "LEAVE" } ───────────────►│                               │
  │   (or TCP connection drops)         │── HDEL presence:{id}:user ───►│
  │                                     │── UNSUBSCRIBE doc:{id} ──────►│
  │                                     │── PUBLISH presence.left ─────►│
  │◄── TCP FIN ─────────────────────────│                               │
```

### The Five Lifecycle States

```
CONNECTING → AUTHENTICATING → JOINING → ACTIVE → DISCONNECTED
                                                       │
                                              ┌────────┴────────┐
                                              │                 │
                                         GRACEFUL          ABNORMAL
                                         (LEAVE msg)     (TCP drop, crash)
                                              │                 │
                                         cleanup         TTL expiry
                                         immediately     in Redis (30s)
```

**CONNECTING:** TCP handshake + HTTP Upgrade. JWT extracted from `Authorization` header or `token` query param. If invalid, return `403` — never let an unauthenticated connection reach the WebSocket layer.

**AUTHENTICATING:** JWT decoded, user_id extracted, expiry checked. Permission also checked here: does this user have access to this document? A valid JWT from a user with no permission must be rejected.

**JOINING:** Client sends `JOIN` message. Server subscribes to Redis channel, registers presence, sends back current presence state (all other online users and their cursors).

**ACTIVE:** The steady state. Client sends ops and cursor updates; server broadcasts remote ops and presence changes.

**DISCONNECTED (graceful):** Client sends `LEAVE`. Server tears down cleanly — removes from presence, unsubscribes from Redis channel if no other local connections to this document.

**DISCONNECTED (abnormal):** TCP drops without a `LEAVE`. Server detects via heartbeat timeout. Presence expires via Redis TTL after 30 seconds.

---

## 4. Authentication

### Why JWT at the HTTP Upgrade handshake?

WebSocket connections persist for the lifetime of the editing session — potentially 20-30 minutes. You cannot re-authenticate mid-connection with HTTP headers (there are none after upgrade). The authentication decision must be made once, at connection time.

### The authentication flow

```
1. Client obtains JWT via POST /api/auth/login  (HTTP REST)
2. Client connects: GET /ws/documents/{id}
                    Header: Authorization: Bearer <jwt>
3. Server decodes JWT:
   - Verify signature (HMAC-SHA256)
   - Check exp claim — reject if expired
   - Extract user_id from payload
4. Server checks permission:
   - Cache lookup: Redis GET permission:{doc_id}:{user_id}  (30s TTL)
   - Cache miss: SELECT role FROM document_permissions WHERE ...
   - Cache write: store result for 30s
5. VIEWER role → reject OPERATION messages (read-only enforcement)
6. All checks pass → 101 Switching Protocols
```

### JWT expiry problem

A user starts editing at 09:00. Their JWT expires at 09:30. The WebSocket connection is still alive.

| Option | Behavior | Problem |
|---|---|---|
| A — Disconnect on expiry | Close connection at 09:30 | User loses in-progress work. Bad UX. |
| B — Ignore expiry after connection | Never re-check | Revoked users stay connected indefinitely. Security risk. |
| **C — In-band token refresh (chosen)** | Client sends new JWT over WebSocket before expiry | No reconnect. Secure. No data loss. |

```
Client tracks JWT expiry locally.
At (expiry - 60 seconds): client calls POST /api/auth/refresh (HTTP)
Client sends: { type: "TOKEN_REFRESH", token: "<new_jwt>" }
Server validates new token, updates connection's auth context.
```

### Per-message authorization

JWT at connection time is not enough. Every operation must be re-authorized:

```
Receive OPERATION message:
  1. Is the connection's token still valid?
  2. Does this user still have EDITOR+ role? (Redis cache, 30s TTL)
  3. Is the operation_type valid for this role?
  4. Only then: process the operation
```

This ensures revoked permissions propagate within 30 seconds even for active connections.

---

## 5. Scaling Across Multiple Instances

### The Problem

```
Instance A                    Instance B
┌─────────────────┐           ┌─────────────────┐
│  Alice (conn)   │           │  Bob (conn)      │
│  Carol (conn)   │           │  Dave (conn)     │
└─────────────────┘           └─────────────────┘

Alice sends an edit → Instance A persists to Postgres.
Bob and Dave are on Instance B — they never receive Alice's edit.
```

Without a broadcast mechanism, horizontal scaling breaks collaborative editing entirely.

### The Solution: Redis Pub/Sub as the Message Bus

```
Instance A                   Redis Pub/Sub              Instance B
┌──────────────┐             ┌───────────────┐          ┌──────────────┐
│ Alice (conn) │             │               │          │ Bob (conn)   │
│              │──PUBLISH───►│  doc:abc123   │──MSG────►│ Dave (conn)  │
│              │             │               │          │              │
│              │             │               │          │ broadcast to │
└──────────────┘             └───────────────┘          │ Bob & Dave   │
                                                        └──────────────┘
```

**Channel naming:** `doc:{document_id}` — one channel per document.

### Connection Manager (per instance, in-memory)

```
ConnectionManager:
{
  "doc:abc123": {
    "user-1": <WebSocket>,
    "user-3": <WebSocket>
  },
  "doc:xyz789": {
    "user-2": <WebSocket>
  }
}
```

When a Redis Pub/Sub message arrives for `doc:abc123`, the ConnectionManager looks up all local connections for that document and sends to each. No cross-instance WebSocket communication — Redis is the only inter-instance channel.

### Subscribe/Unsubscribe lifecycle

```
User connects to document:
  ConnectionManager.add(doc_id, user_id, ws)
  If first connection to this doc on this instance:
    redis.subscribe("doc:{doc_id}")

User disconnects from document:
  ConnectionManager.remove(doc_id, user_id)
  If last connection to this doc on this instance:
    redis.unsubscribe("doc:{doc_id}")
```

### Fan-out at the edge

Redis delivers **one message per instance** (not per user). Each instance fans it out locally. If 1,000 users are editing the same document across 10 instances, each edit results in 10 Redis deliveries — not 1,000. This is the key scalability property.

### Load Balancer: Sticky Sessions

```
Load Balancer
├── Instance A  ← Alice always routed here (sticky by cookie)
├── Instance B  ← Bob always routed here
└── Instance C  ← Carol always routed here
```

**Cookie-based stickiness** is preferred over IP-based. IP hash fails for users behind NAT (multiple users share one IP → same instance, defeating load balancing).

**Sticky session failure mode:** If Instance A crashes, Alice's connection drops. Client reconnects to any healthy instance. State is recovered from Redis (presence) and Postgres (document state). No data loss — the connection was stateful, the data was not.

---

## 6. Redis Pub/Sub Integration

### Message envelope

```json
{
  "type": "op.applied",
  "document_id": "abc123",
  "user_id": "user-1",
  "server_seq": 1042,
  "payload": {
    "operation_type": "INSERT",
    "operation_payload": { "position": 42, "chars": "hello" },
    "transformed": true
  },
  "published_at": "2026-06-16T10:30:00Z"
}
```

`published_at` enables latency monitoring — measure time from publish to client delivery across instances.

### Message types on Redis channels

| Type | When published | Who consumes |
|---|---|---|
| `op.applied` | After op persisted to Postgres | All WS instances → broadcast to document clients |
| `cursor.updated` | On cursor movement | All WS instances → broadcast to document clients |
| `presence.joined` | On user JOIN | All WS instances → broadcast to document clients |
| `presence.left` | On user LEAVE or TTL expiry | All WS instances → broadcast to document clients |
| `snapshot.created` | After background snapshot job | All WS instances → optional client notification |

### Redis Pub/Sub vs. Redis Streams

| | Pub/Sub | Streams |
|---|---|---|
| Delivery | Fire and forget | Persistent, consumer groups |
| Message replay | No — missed = gone | Yes — replay from offset |
| Consumer tracking | No | Yes (ACK mechanism) |
| Ordering | Per-channel | Per-stream |
| Use case | Ephemeral broadcast | Durable event log |

**Why Pub/Sub for inter-instance broadcast:**
Cursor updates and presence events are ephemeral — missing one is fine, the next update corrects it. Ops are already durable in Postgres — Redis is only the live broadcast mechanism, not the source of truth. Streams add consumer group complexity with no benefit here.

**Where Streams belong:** If you needed guaranteed delivery to an analytics pipeline, search indexer, or audit service that can be temporarily down. Those consumers need every event and need replay capability.

### Ordering guarantee

Redis Pub/Sub delivers messages to a single subscriber in order. Across subscribers (instances), there is no global ordering guarantee. This doesn't matter: correctness ordering is enforced by `sequence_number` in Postgres and in the op payload. Clients buffer and apply ops in `server_seq` order regardless of delivery timing.

### Redis connection pool design

```
Per WS instance:
├── 1 dedicated subscribe connection  ← blocking, can't do regular commands
└── N pooled connections              ← presence writes, permission cache, publish
```

Never mix subscribe and regular connections — a subscribing connection cannot execute regular commands while in subscribe mode.

---

## 7. Heartbeat & Presence

### The heartbeat mechanism

WebSocket connections can die silently — no TCP FIN, no CLOSE frame (mobile network switches, NAT timeout, laptop sleeps). Without detection, the server holds dead connections and stale presence forever.

```
CLIENT                          SERVER
  │                               │
  │◄── { type: "PING" } ──────────│  every 30s
  │                               │
  │── { type: "PONG" } ──────────►│
  │                               │
  │   (no PONG within 10s)        │
  │                               │──► mark connection dead
  │                               │──► cleanup presence
  │                               │──► close socket
```

**Two-layer heartbeat:**
1. **WebSocket protocol PING/PONG** (binary frames) — detects TCP-level failures
2. **Application-level heartbeat** — client sends `{ type: "HEARTBEAT" }` every 15s, server refreshes Redis presence TTL

If a client stops sending heartbeats (tab hidden, user idle), presence expires after 30s and others see the user leave.

### Presence data in Redis

```
Redis Hash: presence:{document_id}
Key:   {user_id}
Value: {
  "user_id": "user-1",
  "name": "Alice",
  "color": "#4A90E2",
  "cursor_position": 142,
  "selection": { "anchor": 142, "head": 158 },
  "last_seen": "2026-06-16T10:30:00Z"
}
TTL: 30 seconds (refreshed on each heartbeat)
```

**Color assignment:** Deterministic hash of `user_id` → color. Same user always gets same color across sessions — prevents cursors changing colors on reconnect.

---

## 8. Failure Recovery & Reconnect Logic

### Client-side reconnect: Exponential backoff with jitter

```
CONNECTION LOST
      │
      ▼
Wait: min(base * 2^attempt, max_wait) + random_jitter

base     = 1s
max_wait = 30s
jitter   = random(0, 1s)

Attempt 1: ~1s
Attempt 2: ~2s
Attempt 3: ~4s
Attempt 4: ~8s
Attempt 5: ~16s
Attempt 6+: ~30s (capped)
```

**Why jitter?** Without it, all clients that disconnect simultaneously (server restart) retry at the same intervals — synchronized spikes that crash the recovering server. This is the thundering herd problem. Jitter spreads reconnections across time.

### What the client preserves across disconnections

```
Client-side buffer (in memory):
{
  "pending_ops": [
    { "type": "OPERATION", "payload": {...}, "client_seq": 47, "idempotency_key": "uuid-1" },
    { "type": "OPERATION", "payload": {...}, "client_seq": 48, "idempotency_key": "uuid-2" }
  ],
  "last_confirmed_server_seq": 1041,
  "local_document_state": { ... }
}
```

**On reconnect:**
1. Client sends `JOIN` with `last_known_server_seq: 1041`
2. Server fetches all events with `sequence_number > 1041` from Postgres
3. Server sends missed events to client (catch-up replay)
4. Client applies missed events to local state (OT-transforms against pending ops)
5. Client re-sends pending ops from buffer
6. Server deduplicates via `idempotency_key` — safe to re-send

### Server-side failure modes

| Failure | Detection | Recovery |
|---|---|---|
| WS instance crashes | Load balancer health check fails | Clients reconnect to healthy instance; state in Redis + Postgres |
| Redis connection lost | `redis.ping()` fails | Fall back to local-only broadcast; log alert; no data loss (Postgres is source of truth) |
| Postgres write fails | Exception on INSERT | Return ERROR to client; client retries with same idempotency key; op NOT broadcast |
| Redis Pub/Sub message lost | No ACK in Pub/Sub | Acceptable for cursors/presence; ops confirmed via direct ACK to originating client |
| Network partition between instances | Instances can't reach Redis | Each instance isolated temporarily; resolve on Redis recovery via sequence number reconciliation |

### The critical invariant

**An operation is never broadcast to other clients until it is durably written to Postgres.**

If Postgres write fails:
- Do NOT publish to Redis
- Do NOT send ACK to client
- Return ERROR to client
- Client retries with same idempotency key

Broadcasting before persisting and then failing the write means other clients have applied an operation that doesn't exist in the source of truth. This is silent corruption — the worst failure mode.

---

## 9. FastAPI WebSocket Service Structure

### Service decomposition

```
websocket/
├── connection_manager.py    ← in-memory registry of doc → {user → ws}
├── authenticator.py         ← JWT validation + permission check at upgrade
├── message_router.py        ← dispatch incoming messages by type
├── handlers/
│   ├── operation_handler.py ← OT transform → Postgres persist → Redis publish
│   ├── cursor_handler.py    ← Redis publish cursor update
│   ├── presence_handler.py  ← Redis presence register/deregister
│   └── undo_handler.py      ← find inverse op → persist → publish
├── redis_subscriber.py      ← listens to Redis, fans out to local connections
└── heartbeat.py             ← PING/PONG + presence TTL refresh
```

### Async concurrency model

FastAPI uses `asyncio` — a single event loop per process. When one handler awaits a DB write, the event loop processes other connections' messages. This is why async FastAPI handles thousands of concurrent WebSocket connections with far less memory than thread-per-connection models.

| Model | Memory per connection | 10,000 connections |
|---|---|---|
| Thread-per-connection (Java) | ~1MB | ~10GB RAM |
| asyncio coroutines (Python) | ~10KB | ~100MB RAM |

**GIL caveat:** CPU-bound OT transformation will block the event loop. Mitigation: OT for text ops is microseconds in practice — not a real bottleneck. If it becomes one, offload to `ProcessPoolExecutor`.

### Message processing pipeline (per incoming op)

```
Receive WS message
       │
       ▼
Parse JSON + validate schema (Pydantic)
       │
       ▼
Authorize (role check via Redis cache)
       │
       ▼
Route by message type
       │
  ┌────▼────┐
  │OPERATION│
  └────┬────┘
       │
       ▼
OT Engine: transform against concurrent ops
       │
       ▼
asyncpg: INSERT into document_events (Postgres)
       │
       ▼  ← only if INSERT succeeded
Redis PUBLISH to doc:{document_id}
       │
       ▼
Send OPERATION_ACK to originating client
```

---

## 10. Scalability Concerns

**Concurrent connections per instance**
A single FastAPI async process handles 10,000–50,000 WebSocket connections. Beyond that, spawn multiple Uvicorn worker processes behind the load balancer. Each process has its own ConnectionManager and Redis subscriber.

**Hot documents (viral/large documents)**
10,000 users on one document × 5 ops/sec = 50,000 writes/sec to Postgres for one document's event rows. Mitigation: op batching (collect ops over 50ms windows and write in bulk), or shard documents across Postgres primaries by document_id hash.

**Redis Pub/Sub fan-out at scale**
Redis delivers one message per subscribed instance. Fan-out to users happens locally. Scales linearly with instance count, not user count.

---

## 11. Interview Questions This Phase Addresses

**"How does your WebSocket server scale horizontally?"**
Redis Pub/Sub as the inter-instance message bus. One channel per document. Each instance subscribes when it has a local connection, unsubscribes when the last local connection leaves. Fan-out happens at the instance level — Redis delivers one message per instance, not one per user.

**"What happens if the server holding my WebSocket connection crashes?"**
Connection drops. Client detects via heartbeat timeout. Exponential backoff + jitter reconnect to any healthy instance. Client sends `JOIN` with `last_known_server_seq`. Server replays missed events from Postgres. Client re-sends buffered pending ops with idempotency keys. Full recovery in seconds with zero data loss.

**"How do you authenticate WebSocket connections?"**
JWT in the HTTP Upgrade request's `Authorization` header (or `?token=` query param). Authentication happens once at connection time. Token refresh handled via in-band `TOKEN_REFRESH` message without reconnecting. Per-message authorization on every operation via cached permission lookup.

**"Pub/Sub vs. Streams — why did you choose Pub/Sub?"**
Pub/Sub is fire-and-forget ephemeral broadcast; Streams are durable with consumer groups and replay. Cursor and presence events are ephemeral — missing one is fine. Ops are durable in Postgres — Redis is only the live broadcast mechanism. Streams would add ACK management complexity with no benefit for this use case.

**"Why exponential backoff with jitter?"**
Without jitter, all clients disconnected simultaneously (server restart) retry at the same intervals — synchronized spikes that overwhelm the recovering server. This is the thundering herd problem. Jitter randomizes retry times, spreading load across time.

**"How do you handle a user who goes offline mid-edit?"**
Client buffers pending ops locally with idempotency keys. On reconnect, client receives missed server ops (via sequence number catch-up), OT-transforms buffered ops against them, then re-submits. Server deduplicates via idempotency key. User's changes are preserved and correctly merged.

**"What is the most important ordering invariant in your system?"**
An operation is never broadcast to other clients until it is durably written to Postgres. If the DB write fails, the op is rejected — not broadcast, not acknowledged. This prevents divergence between what clients see and what the source of truth contains.

**"How does Python's async model help here vs. Java threads?"**
asyncio coroutines use ~10KB of memory each vs ~1MB per Java thread. 10,000 concurrent WebSocket connections consume ~100MB with asyncio vs ~10GB with threads. The event loop multiplexes I/O across all coroutines, so awaiting a DB write on one connection doesn't block others.
