# Phase 6: Implementation Roadmap

---

## 1. Goal

Translate five phases of architecture into an ordered, commit-by-commit build plan. The sequence matters as much as the content — building in the wrong order means you integrate everything at the end and discover problems too late. This roadmap is designed so every milestone produces a working, testable system — never a half-built one.

---

## 2. Guiding Principles for Build Order

```
1. VERTICAL SLICES over horizontal layers
   Don't build all models, then all repos, then all services.
   Build one complete feature end-to-end, then the next.

2. WORKING SOFTWARE at every milestone
   Each milestone ends with something you can run and verify.
   Not "the models are done" — "I can create a document via API."

3. DEFER COMPLEXITY
   Build single-user before multi-user.
   Build persistence before caching.
   Build correctness before performance.

4. TEST THE HARD PARTS FIRST
   OT engine and event replay are the most failure-prone.
   Unit test them in isolation before wiring them to WebSockets.
```

---

## 3. Folder Structure

```
docify/
│
├── backend/                          ← Python FastAPI application
│   ├── app/
│   │   ├── main.py                   ← FastAPI app factory, lifespan, routers
│   │   ├── config.py                 ← Settings (Pydantic BaseSettings)
│   │   ├── dependencies.py           ← FastAPI Depends() wiring (DI root)
│   │   │
│   │   ├── domain/                   ← Pure domain objects, no I/O
│   │   │   ├── models.py             ← Document, User, Event, Snapshot (dataclasses)
│   │   │   ├── commands.py           ← InsertCommand, DeleteCommand, FormatCommand
│   │   │   ├── events.py             ← DocumentEvent, AuditLog (domain events)
│   │   │   └── errors.py             ← PermissionDenied, ConflictError, etc.
│   │   │
│   │   ├── ot/                       ← OT engine (pure functions, no I/O)
│   │   │   ├── strategy.py           ← TransformStrategy interface
│   │   │   ├── rich_text_ot.py       ← RichTextOTStrategy (Delta-based)
│   │   │   ├── compose.py            ← Delta composition for snapshots
│   │   │   └── invert.py             ← Delta inversion for undo
│   │   │
│   │   ├── repositories/             ← Data access interfaces + implementations
│   │   │   ├── base.py               ← Abstract base classes (interfaces)
│   │   │   ├── document_repo.py      ← PostgresDocumentRepository
│   │   │   ├── event_repo.py         ← PostgresEventRepository
│   │   │   ├── snapshot_repo.py      ← PostgresSnapshotRepository
│   │   │   ├── permission_repo.py    ← PostgresPermissionRepository (Redis cache-aside)
│   │   │   ├── audit_repo.py         ← PostgresAuditRepository
│   │   │   └── presence_repo.py      ← RedisPresenceRepository
│   │   │
│   │   ├── services/                 ← Business logic (no I/O except via repos)
│   │   │   ├── auth_service.py       ← JWT issue, verify, refresh
│   │   │   ├── document_service.py   ← CRUD, permission checks
│   │   │   ├── operation_service.py  ← OT transform, persist, publish
│   │   │   ├── snapshot_service.py   ← Snapshot creation, trigger evaluation
│   │   │   ├── presence_service.py   ← Join, leave, heartbeat, cursor
│   │   │   └── audit_service.py      ← Append audit logs
│   │   │
│   │   ├── factories/                ← Object construction
│   │   │   ├── operation_factory.py  ← raw WS payload → Command
│   │   │   ├── event_factory.py      ← Command → DocumentEvent
│   │   │   └── message_factory.py    ← server → client WS message shapes
│   │   │
│   │   ├── websocket/                ← WS layer (stateful, per-connection)
│   │   │   ├── connection_manager.py ← in-memory doc → {user → ws} registry
│   │   │   ├── router.py             ← FastAPI WS endpoint, message dispatch
│   │   │   ├── authenticator.py      ← JWT + permission check at upgrade
│   │   │   ├── redis_subscriber.py   ← Redis Pub/Sub → local broadcast
│   │   │   └── heartbeat.py          ← PING/PONG + presence TTL refresh
│   │   │
│   │   ├── api/                      ← REST HTTP layer
│   │   │   ├── auth.py               ← /api/auth/*
│   │   │   ├── documents.py          ← /api/documents/*
│   │   │   ├── permissions.py        ← /api/documents/{id}/permissions
│   │   │   ├── history.py            ← /api/documents/{id}/history
│   │   │   └── audit.py              ← /api/documents/{id}/audit
│   │   │
│   │   └── infrastructure/           ← External system clients
│   │       ├── database.py           ← asyncpg pool setup, migrations runner
│   │       └── redis.py              ← Redis client setup, pub/sub connection
│   │
│   ├── migrations/
│   │   ├── 001_create_users.sql
│   │   ├── 002_create_documents.sql
│   │   ├── 003_create_events.sql
│   │   ├── 004_create_snapshots.sql
│   │   ├── 005_create_permissions.sql
│   │   └── 006_create_audit_logs.sql
│   │
│   └── tests/
│       ├── unit/
│       │   ├── test_ot_engine.py
│       │   ├── test_commands.py
│       │   ├── test_operation_factory.py
│       │   └── test_snapshot_compose.py
│       ├── integration/
│       │   ├── test_event_repo.py
│       │   ├── test_operation_service.py
│       │   └── test_snapshot_service.py
│       └── e2e/
│           ├── test_ws_collaboration.py
│           └── test_reconnect.py
│
├── frontend/                         ← React + TypeScript
│   ├── src/
│   │   ├── main.tsx
│   │   ├── App.tsx
│   │   ├── store/
│   │   │   ├── documentStore.ts      ← document state, pending ops, server seq
│   │   │   ├── presenceStore.ts      ← online users, cursors, colors
│   │   │   └── authStore.ts
│   │   ├── ws/
│   │   │   ├── wsClient.ts           ← connect, send, reconnect logic
│   │   │   ├── messageHandler.ts     ← dispatch incoming messages by type
│   │   │   └── pendingBuffer.ts      ← client-side op queue
│   │   ├── ot/
│   │   │   ├── commands.ts
│   │   │   └── transform.ts          ← client-side OT transformation
│   │   ├── components/
│   │   │   ├── Editor/
│   │   │   │   ├── Editor.tsx
│   │   │   │   ├── CursorOverlay.tsx
│   │   │   │   └── Toolbar.tsx
│   │   │   ├── Presence/
│   │   │   │   └── PresencePanel.tsx
│   │   │   ├── History/
│   │   │   │   └── VersionHistory.tsx
│   │   │   └── Auth/
│   │   │       ├── Login.tsx
│   │   │       └── Register.tsx
│   │   └── api/
│   │       ├── authApi.ts
│   │       └── documentsApi.ts
│   ├── package.json
│   └── tsconfig.json
│
├── docs/
├── docker-compose.yml
├── docker-compose.prod.yml
├── Dockerfile.backend
├── Dockerfile.frontend
└── .env.example
```

---

## 4. Milestones Overview

```
M1  → Project skeleton + infrastructure
M2  → Auth (register, login, JWT)
M3  → Document CRUD (single user, no real-time)
M4  → OT engine (pure logic, fully tested)
M5  → Event sourcing (persist ops, replay, snapshots)
M6  → WebSocket single-server (real-time, one instance)
M7  → WebSocket multi-server (Redis Pub/Sub, horizontal scale)
M8  → Presence + cursors
M9  → Undo/Redo
M10 → Version history + audit log
M11 → Frontend (editor + real-time)
M12 → Observability + production hardening
```

Each milestone ends with a working, runnable system. Never a half-built one.

---

## 5. Milestone Detail & Commit Plan

---

### M1 — Project Skeleton + Infrastructure

**Goal:** Postgres and Redis running locally, migrations executing, health check endpoint live.

**Why first:** Every other milestone depends on being able to run the system.

```
1. chore: init repo structure — backend/, frontend/, docs/
   └── .gitignore, .env.example, README.md

2. chore: add docker-compose for local Postgres and Redis
   └── postgres:16, redis:7, health checks

3. feat: FastAPI app skeleton with lifespan and health endpoint
   └── app/main.py, app/config.py
   └── GET /health → { "status": "ok", "db": "ok", "redis": "ok" }

4. feat: asyncpg pool setup and connection test
   └── app/infrastructure/database.py

5. feat: Redis client setup and connection test
   └── app/infrastructure/redis.py

6. feat: migration runner and initial schema migrations
   └── migrations/001 through 006
   └── migrations run on startup

7. chore: Dockerfile.backend with uvicorn entrypoint
```

**Verification:** `docker-compose up` → `GET /health` → 200 with db and redis green.

---

### M2 — Authentication

**Goal:** Users can register and log in. JWT issued. Protected endpoints return 401 without valid token.

**Why second:** Every subsequent feature requires knowing who the user is.

```
8.  feat: User domain model and errors
    └── app/domain/models.py, app/domain/errors.py

9.  feat: PostgresUserRepository
    └── .create(), .get_by_email(), .get_by_id()

10. feat: AuthService — password hash, JWT issue and verify
    └── bcrypt for hashing, python-jose for JWT

11. feat: Auth REST endpoints
    └── POST /api/auth/register
    └── POST /api/auth/login
    └── POST /api/auth/refresh

12. feat: JWT dependency for protected routes
    └── app/dependencies.py — get_current_user: Depends

13. test: unit tests for AuthService (no DB)
14. test: integration tests for auth endpoints
```

**Verification:** Register → login → receive JWT → call protected endpoint with/without token.

---

### M3 — Document CRUD (Single User, No Real-Time)

**Goal:** Authenticated users can create, list, read, rename, and delete documents. Permissions enforced.

```
15. feat: Document and Permission domain models
16. feat: PostgresDocumentRepository
17. feat: PostgresPermissionRepository with Redis cache-aside
    └── get_role() checks Redis (30s TTL) before Postgres

18. feat: DocumentService — create, get, list, rename, delete
19. feat: Document REST endpoints
    └── GET/POST /api/documents
    └── GET/PUT/DELETE /api/documents/{id}

20. feat: Permission REST endpoints
    └── POST/GET/DELETE /api/documents/{id}/permissions

21. test: unit tests for DocumentService
22. test: integration tests for document endpoints
```

**Verification:** Create document → share with another user → verify role-based access control.

---

### M4 — OT Engine (Pure Logic, Fully Tested)

**Goal:** OT transformation algorithm implemented and exhaustively tested with no database, no WebSocket, no Redis.

**Why before WebSockets:** Testing in isolation means when bugs appear, you know they are in the algorithm, not surrounding infrastructure.

```
23. feat: TransformStrategy interface and Command base class
    └── app/ot/strategy.py, app/domain/commands.py

24. feat: InsertCommand and DeleteCommand with execute and inverse
25. feat: FormatCommand with execute and inverse
26. feat: Delta compose function (for snapshot creation)
    └── app/ot/compose.py

27. feat: Delta invert function (for undo)
    └── app/ot/invert.py

28. feat: RichTextOTStrategy — transform(op_a, op_b)
    └── Handles all op type combinations: INSERT×INSERT, INSERT×DELETE, etc.
    └── Handles FORMAT attribute interactions

29. test: OT convergence property tests
    └── Property: transform(A,B).apply + transform(B,A).apply → same state
    └── All op type combinations covered

30. test: Command execute/inverse round-trip tests
    └── Property: apply(apply(state, cmd), cmd.inverse()) == state

31. feat: OperationFactory with registry pattern
32. test: OperationFactory — all types, unknown type raises
```

**Verification:** `pytest tests/unit/` — all OT property tests pass. No database required.

---

### M5 — Event Sourcing (Persist, Replay, Snapshot)

**Goal:** Operations persisted as events. Documents reconstructed by replay. Snapshots bound replay cost.

**Why before WebSockets:** Event persistence must be correct before real-time broadcasting.

```
33. feat: DocumentEvent domain model and DocumentEventFactory
34. feat: PostgresEventRepository
    └── .append(), .get_events_after(), .get_latest_seq()
    └── .find_by_idempotency_key() for deduplication

35. feat: Redis atomic sequence number counter
    └── INCR doc:seq:{document_id} before every INSERT

36. feat: Snapshot domain model and PostgresSnapshotRepository
37. feat: Document reconstruction (replay) in DocumentService
    └── load_document() → snapshot + delta replay

38. feat: SnapshotService — create snapshot, trigger evaluation
    └── Distributed lock via Redis SET NX EX 30

39. feat: EventCountStrategy (default: every 100 events)
40. feat: DI wiring for event repo, snapshot service, operation service

41. test: integration — append event, verify persisted, replay state
42. test: integration — snapshot creation and reload
43. test: snapshot compose correctness
```

**Verification:** Append 150 events → verify snapshot created at event 100 → verify document load replays only 50 events.

---

### M6 — WebSocket Single-Server Real-Time

**Goal:** Two clients on the same server can collaboratively edit. Operations flow, are transformed, persisted, and broadcast.

```
44. feat: ConnectionManager — in-memory doc → {user → ws} registry
    └── add(), remove(), broadcast(), get_users_in_document()

45. feat: WebSocket authenticator — JWT + permission at HTTP upgrade
46. feat: WebSocket router — endpoint, message dispatch
    └── GET /ws/documents/{id}

47. feat: PresenceRepository (Redis) and PresenceService
48. feat: JOIN handler — subscribe, register presence, send PRESENCE_STATE
49. feat: OPERATION handler — OT transform → persist → local broadcast
    └── No Redis Pub/Sub yet

50. feat: CURSOR_UPDATE handler — update Redis presence, local broadcast
51. feat: LEAVE handler and disconnect cleanup
52. feat: Heartbeat — PING/PONG + presence TTL refresh
53. feat: WebSocketMessageFactory — all server→client message shapes

54. test: e2e — two WS clients, one document, concurrent edits converge
```

**Verification:** Two browser tabs → type in one → appears in the other within 100ms.

---

### M7 — WebSocket Multi-Server (Redis Pub/Sub)

**Goal:** Two separate server processes can broadcast operations to each other's clients.

```
55. feat: RedisPublisher — publish typed messages to doc:{id} channel
56. feat: RedisSubscriber — subscribe to doc:{id}, fan-out to local connections
    └── Runs as background asyncio task per instance

57. refactor: OPERATION handler publishes to Redis instead of broadcasting locally
    └── Broadcast comes from RedisSubscriber
    └── Originating client still gets direct OPERATION_ACK

58. refactor: CURSOR_UPDATE and PRESENCE handlers publish to Redis
59. feat: Subscribe/Unsubscribe lifecycle in ConnectionManager
    └── Subscribe on first local connection to document
    └── Unsubscribe when last local connection leaves

60. feat: docker-compose.prod.yml — two backend instances + nginx sticky sessions
61. test: e2e — client on instance 1, client on instance 2, edits propagate
```

**Verification:** Two backend processes. Client A on instance 1, client B on instance 2. Type in A → appears in B.

---

### M8 — Presence + Cursors

**Goal:** Cursor positions visible for all online users. Users appear/disappear correctly. Colors stable across reconnects.

```
62. feat: Deterministic color assignment from user_id hash
63. feat: Full CURSOR_UPDATE flow — frontend sends, backend broadcasts
64. feat: Presence expiry via Redis TTL — user disappears after 30s idle
65. feat: TOKEN_REFRESH in-band WebSocket message
    └── Validates new JWT, updates connection auth context without reconnecting

66. feat: Reconnect catch-up — JOIN with last_known_server_seq
    └── Server sends all events since that sequence number
```

---

### M9 — Undo/Redo

**Goal:** Each user can undo and redo their own operations in a collaborative context.

```
67. feat: Per-user undo stack in Redis
    └── undo_stack:{doc_id}:{user_id} — push on every user op

68. feat: UNDO handler — find last user op, compute inverse, persist as UNDO event
69. feat: REDO handler
    └── redo_stack:{doc_id}:{user_id}
    └── Push on undo, pop on redo, clear on new user op

70. test: undo in isolation (single user)
71. test: undo after concurrent edit (OT correctness)
72. test: e2e — user A undoes while user B continues editing
```

**Verification:** User A types "Hello". User B types " World". User A undoes → "Hello" removed, " World" intact.

---

### M10 — Version History + Audit Log

**Goal:** Users can browse full version history. Audit log captures business-level actions.

```
73. feat: PostgresAuditRepository and AuditService
    └── Appended on: create, share, permission change, delete

74. feat: Version history REST endpoint
    └── GET /api/documents/{id}/history?cursor=&limit=50

75. feat: Document reconstruction at arbitrary sequence number
    └── reconstruct_at(document_id, sequence_number)

76. feat: Audit log REST endpoint
    └── GET /api/documents/{id}/audit

77. test: version history pagination
78. test: reconstruction at seq N matches expected state
```

---

### M11 — Frontend

**Goal:** React UI with real-time collaborative editing, presence indicators, cursor overlays, version history.

**Why last:** Backend contract (WS protocol + REST API) is fully defined and tested. Frontend is a consumer.

```
79.  chore: Vite + React + TypeScript scaffold, Tailwind CSS
80.  feat: authStore (Zustand) + Login and Register pages
81.  feat: REST API client — authApi.ts, documentsApi.ts
82.  feat: Document list page — create, list, open
83.  feat: wsClient.ts — connect, send, exponential backoff reconnect
84.  feat: pendingBuffer.ts — queue ops, replay on reconnect
85.  feat: documentStore.ts — canonical state, apply remote ops in seq order
86.  feat: Quill editor integration (Editor.tsx)
     └── Local op generation → Command → send via wsClient
87.  feat: messageHandler.ts — dispatch OPERATION_ACK, REMOTE_OPERATION, etc.
88.  feat: Client-side OT — transform pending ops against incoming server ops
89.  feat: presenceStore.ts — track online users, cursor positions, colors
90.  feat: CursorOverlay.tsx — render remote cursors on editor
91.  feat: PresencePanel.tsx — avatar stack of online users
92.  feat: VersionHistory.tsx — browse historical versions
93.  feat: Document sharing UI — invite by email, set role
```

---

### M12 — Observability + Production Hardening

**Goal:** System is observable, deployment production-ready, failure scenarios handled gracefully.

```
94.  feat: Structured JSON logging with correlation IDs
     └── Every request/WS message tagged with trace_id

95.  feat: Prometheus metrics endpoint (/metrics)
     └── ws_connections_active (gauge)
     └── ws_messages_total (counter, by type)
     └── op_latency_ms (histogram: receive → ACK)
     └── snapshot_creation_total (counter)
     └── db_query_latency_ms (histogram, by query)

96.  feat: Health check with dependency status
97.  feat: Rate limiting on WebSocket ops (Redis token bucket)
     └── Max ops/sec per user per document

98.  feat: Global error handler — structured error responses
99.  feat: Graceful shutdown — drain connections, finish in-flight ops
100. feat: docker-compose.prod.yml — nginx, two backends, postgres, redis
101. chore: GitHub Actions CI — lint, unit tests, integration tests on PR
102. chore: Render/Railway deployment config
```

---

## 6. Development Order Summary

```
WEEK 1-2:   M1 + M2     Infrastructure + Auth
WEEK 3:     M3          Document CRUD
WEEK 4:     M4          OT Engine (tests first, no I/O)
WEEK 5:     M5          Event Sourcing
WEEK 6-7:   M6          WebSocket single-server
WEEK 8:     M7          WebSocket multi-server (Redis Pub/Sub)
WEEK 9:     M8 + M9     Presence, Cursors, Undo/Redo
WEEK 10:    M10         Version History + Audit Log
WEEK 11-12: M11         Frontend
WEEK 13:    M12         Observability + Production Hardening
```

**With a frontend developer joining at M6:** frontend work (M11) can run in parallel from week 6. Total wall-clock time drops to ~9 weeks.

---

## 7. Git Branch Strategy

```
main        ← always deployable, protected, requires PR
develop     ← integration branch, PR target
feature/*   ← one branch per milestone
hotfix/*    ← production bug fixes only

Branch names:
  feature/m1-infrastructure
  feature/m2-auth
  feature/m3-document-crud
  feature/m4-ot-engine
  feature/m5-event-sourcing
  feature/m6-websocket-single
  feature/m7-websocket-multi
  feature/m8-presence-cursors
  feature/m9-undo-redo
  feature/m10-history-audit
  feature/m11-frontend
  feature/m12-observability
```

**Commit message convention (Conventional Commits):**
```
feat:     new feature
fix:      bug fix
refactor: no behaviour change
test:     adding or fixing tests
chore:    tooling, config, dependencies
docs:     documentation only
perf:     performance improvement

Examples:
  feat: add RichTextOTStrategy with Delta composition
  test: add OT convergence property tests for INSERT×INSERT
  fix: prevent double snapshot creation under concurrent triggers
  refactor: extract permission cache logic into PermissionRepository
  perf: add composite index on (document_id, sequence_number)
```

---

## 8. What to Defer (and Why)

| Feature | Why Defer | When to Add |
|---|---|---|
| Offline support (service worker) | Adds client sync complexity before core is stable | After M11 |
| Full-text document search | Requires pg_tsvector or Elasticsearch | After v1 ships |
| Email notifications | Needs email provider, background job queue | After core is stable |
| Event compaction (archival) | Only needed at scale, months of data | When storage becomes visible |
| CRDT migration | Only if OT proves insufficient for offline-first | If hard requirement emerges |
| Fine-grained permissions (per section) | AttributeBasedStrategy is complex | Only if RBAC proves insufficient |
| Mobile app | Entirely separate effort | After web is stable |

---

## 9. The Interview Story This Roadmap Tells

When asked *"walk me through how you built this"*:

**"I built it in vertical slices, not horizontal layers. Infrastructure first — so I always had a running system. Then I built and exhaustively tested the OT engine in complete isolation — no database, no WebSocket — before wiring it into anything. When bugs appeared in real-time editing, I knew they were in the integration layer, not the algorithm.**

**I deferred multi-server complexity until single-server was proven correct. Adding Redis Pub/Sub was a contained change — I replaced local broadcasting with publishing to Redis, and the subscriber handled fan-out. The ConnectionManager and operation handler didn't change.**

**The frontend came last because the backend contract was fully defined and tested by then. The frontend is a consumer of that contract. Building it earlier would have meant constant interface churn as the WebSocket protocol evolved."**

This demonstrates: systems thinking, risk management, testability discipline, and the ability to decompose a complex system into deliverable increments. That is what staff-level engineers are evaluated on.
