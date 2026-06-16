# Phase 5: Design Patterns in Docify

---

## 1. Goal

Design patterns are not decoration — they are solutions to recurring structural problems. This phase maps each pattern to the exact location in the Docify architecture where it solves a real problem, explains what goes wrong without it, and frames each in interview language. Every pattern here is load-bearing.

---

## 2. Pattern Map (Architecture View)

```
┌─────────────────────────────────────────────────────────────────────┐
│                         CLIENT (React)                              │
│                                                                     │
│   Observer ──────────────► Document state → UI re-render           │
│   Command  ──────────────► User action → Operation object          │
└────────────────────────────────┬────────────────────────────────────┘
                                 │ WebSocket
┌────────────────────────────────▼────────────────────────────────────┐
│                      FASTAPI WS LAYER                               │
│                                                                     │
│   Observer ──────────────► Redis subscriber → ConnectionManager    │
│   Strategy ──────────────► OT transform algorithm (pluggable)      │
│   Factory  ──────────────► Operation object construction           │
└────────────────────────────────┬────────────────────────────────────┘
                                 │
┌────────────────────────────────▼────────────────────────────────────┐
│                      SERVICE LAYER                                  │
│                                                                     │
│   Command  ──────────────► Every operation is a Command object     │
│   Strategy ──────────────► Snapshot trigger policy (pluggable)     │
│   Factory  ──────────────► Event construction from raw payloads    │
│   DI       ──────────────► Services injected, not instantiated     │
└────────────────────────────────┬────────────────────────────────────┘
                                 │
┌────────────────────────────────▼────────────────────────────────────┐
│                      DATA LAYER                                     │
│                                                                     │
│   Repository ────────────► All Postgres + Redis access isolated    │
│   DI         ────────────► Repositories injected into services     │
└─────────────────────────────────────────────────────────────────────┘
```

---

## 3. Observer Pattern

### What it is

Define a one-to-many dependency: when one object changes state, all dependents are notified automatically. The subject knows nothing about who is listening.

### Where it lives in Docify

**Location 1: Redis Pub/Sub → ConnectionManager (server-side)**

```
Redis (subject)
    │
    │  publishes: op.applied, cursor.updated, presence.joined
    ▼
RedisSubscriber (observer)
    │
    │  receives message → looks up local connections
    ▼
ConnectionManager.broadcast(document_id, message)
    │
    ├──► WebSocket conn: Alice
    ├──► WebSocket conn: Carol
    └──► WebSocket conn: Dave
```

Redis does not know how many WS instances exist or how many users are connected. It simply publishes. Every WS instance that has subscribed is an observer. This is a distributed Observer — the subject (Redis channel) and observers (WS instances) are decoupled across process boundaries.

**Location 2: Document state → UI components (client-side)**

```
DocumentStore (subject — holds canonical document state)
    │
    │  state changes on every incoming REMOTE_OPERATION
    ▼
EditorComponent (observer)         ← re-renders the text
CursorOverlayComponent (observer)  ← re-renders peer cursors
PresencePanelComponent (observer)  ← re-renders user avatars
VersionHistoryPanel (observer)     ← updates if watching live
```

React's state management (Zustand/Redux) is an implementation of Observer. The store is the subject. Components subscribe. When the store updates (a remote op arrives), all subscribed components re-render. The store does not import or know about any component.

### What goes wrong without it

Without Observer, the WebSocket handler must directly import and call every component that cares about document state. Adding a new panel (e.g., word count) requires modifying the handler. With Observer, adding a component is: subscribe to the store. The handler is untouched.

### Interview framing

*"The Redis Pub/Sub mechanism is a distributed Observer pattern. Redis is the subject. Each WS server instance is an observer. The decoupling means I can add a new consumer — say, an analytics service — by subscribing it to the same Redis channel with zero changes to the publisher."*

---

## 4. Command Pattern

### What it is

Encapsulate a request as an object. This gives you parameterization, queueing, logging, undo/redo, and retry — without the invoker knowing what the operation does.

### Where it lives in Docify

**Location 1: Every document operation is a Command object**

```
Without Command (procedural):
  if op_type == "INSERT":
      do_insert(position, chars)
  elif op_type == "DELETE":
      do_delete(position, length)
  # grows forever, untestable, unextendable

With Command:
  InsertCommand(position=42, chars="hello", attributes={})
  DeleteCommand(position=42, length=5)
  FormatCommand(position=10, length=20, attributes={"bold": True})

  Each command implements:
    .execute(state)  → new_state
    .inverse()       → Command that undoes this one
    .to_event()      → DocumentEvent (for persistence)
    .validate()      → raises if invalid
```

**Location 2: The undo/redo stack**

```
User's undo stack (per document, per user):
┌────────────────────────────────────────────────┐
│  InsertCommand(pos=0, chars="Hello")   seq=1   │ ← bottom
│  InsertCommand(pos=5, chars=" World")  seq=2   │
│  DeleteCommand(pos=3, length=2)        seq=5   │ ← top (most recent)
└────────────────────────────────────────────────┘

User presses Ctrl+Z:
  cmd     = stack.pop()       ← DeleteCommand at seq=5
  inverse = cmd.inverse()     ← InsertCommand(pos=3, chars="lo")
  inverse.execute(state)      ← apply the inverse
  inverse.to_event()          ← persist as UNDO event (seq=6)
```

The undo stack is a stack of Commands. Undo is: pop a command, call `.inverse()`, execute and persist the inverse as a new event. History is never modified — the inverse is appended. This is only possible because each operation is a self-contained object that knows how to invert itself.

**Location 3: Client-side pending buffer**

```
Client pending buffer (ops sent but not yet ACKed):
[
  InsertCommand(pos=42, chars="H", client_seq=47, idempotency_key="uuid-1"),
  InsertCommand(pos=43, chars="i", client_seq=48, idempotency_key="uuid-2"),
]

On reconnect:
  FOR cmd IN pending_buffer:
    cmd.send_over_websocket()  ← idempotency_key prevents duplicates
```

### What goes wrong without it

Without Command, undo/redo requires scanning the event log and computing inverses ad hoc. Retry logic becomes a pile of conditionals. Adding a new operation type requires touching every place that handles operations. With Command, adding `CommentCommand` is: implement the interface. Nothing else changes.

### Interview framing

*"Every document operation is a Command object with four responsibilities: execute, inverse, persist, and validate. This is what makes undo/redo possible without modifying history — undo is appending the inverse command as a new event. The Command pattern also makes the client pending buffer trivially retryable: each buffered Command carries its own idempotency key and knows how to re-send itself."*

---

## 5. Strategy Pattern

### What it is

Define a family of algorithms, encapsulate each, and make them interchangeable. The client uses the algorithm through a common interface without knowing which concrete algorithm it's running.

### Where it lives in Docify

**Location 1: OT transformation algorithm**

```
TransformStrategy (interface):
  .transform(op_a, op_b) → (op_a_prime, op_b_prime)

Concrete strategies:
  CharacterLevelOTStrategy    ← plain text, no attributes
  RichTextOTStrategy          ← Quill Delta with attributes (current)
  CRDTStrategy                ← if we ever switch to CRDT (future)

Usage:
  class OperationHandler:
    def __init__(self, transform_strategy: TransformStrategy):
      self.strategy = transform_strategy

    def handle_operation(self, incoming_op, concurrent_ops):
      for concurrent_op in concurrent_ops:
        incoming_op = self.strategy.transform(incoming_op, concurrent_op)
      return incoming_op
```

The OT algorithm for plain text is different from the OT algorithm for rich text (which must also transform attributes). If the team migrates to CRDT, the algorithm swaps without touching `OperationHandler`.

**Location 2: Snapshot trigger policy**

```
SnapshotTriggerStrategy (interface):
  .should_snapshot(document_id, events_since_last_snap, time_since_last_snap) → bool

Concrete strategies:
  EventCountStrategy    ← snapshot every N events (default: 100)
  TimeBasedStrategy     ← snapshot every N minutes of activity
  HybridStrategy        ← snapshot on count OR time, whichever comes first
  AdaptiveStrategy      ← snapshot more frequently for hot documents

Usage:
  class SnapshotService:
    def __init__(self, trigger_strategy: SnapshotTriggerStrategy):
      self.strategy = trigger_strategy

    def on_event_persisted(self, document_id):
      if self.strategy.should_snapshot(...):
        self.create_snapshot(document_id)
```

Different document types need different snapshot policies. A legal document with 50 simultaneous users needs snapshots every 50 events. A rarely-touched note can survive with time-based snapshots.

**Location 3: Permission evaluation**

```
PermissionStrategy (interface):
  .can_perform(user_role, operation_type) → bool

Concrete strategies:
  RoleBasedPermissionStrategy    ← OWNER > EDITOR > COMMENTER > VIEWER (current)
  AttributeBasedStrategy         ← per-section, per-user (future)
```

### What goes wrong without it

Without Strategy for OT, the transformation logic is hardcoded in `OperationHandler`. Adding rich text support requires modifying the handler — risking regression in the existing algorithm. With Strategy, you add `RichTextOTStrategy` and the handler is untouched.

### Interview framing

*"The OT transformation algorithm is a Strategy. The OperationHandler depends on a TransformStrategy interface, not a concrete class. This means we can start with a character-level OT implementation and swap in a Delta-based algorithm — or even a CRDT — without modifying the handler. It also makes the algorithm independently unit-testable: I can test CharacterLevelOTStrategy with no WebSocket, no Postgres, no Redis."*

---

## 6. Factory Pattern

### What it is

Define an interface for creating objects but let the factory decide which class to instantiate. Decouples object creation from usage.

### Where it lives in Docify

**Location 1: Operation/Command construction from raw WebSocket payloads**

```
Without Factory:
  if msg["type"] == "INSERT":
    op = InsertCommand(msg["payload"]["position"], ...)
  elif msg["type"] == "DELETE":
    op = DeleteCommand(...)
  # grows every time an operation type is added

With Factory (registry pattern):
  class OperationFactory:
    _registry = {
      "INSERT": InsertCommand,
      "DELETE": DeleteCommand,
      "FORMAT": FormatCommand,
      "UNDO":   UndoCommand,
      "REDO":   RedoCommand,
    }

    @classmethod
    def create(cls, raw_message: dict) -> Command:
      op_type = raw_message["type"]
      command_class = cls._registry.get(op_type)
      if not command_class:
        raise UnknownOperationError(op_type)
      return command_class.from_dict(raw_message["payload"])

Handler becomes:
  op = OperationFactory.create(msg)   ← one line, no conditionals
  op.validate()
  op.execute(state)
```

Adding `CommentCommand` is: register `"COMMENT": CommentCommand`. Handler untouched.

**Location 2: DocumentEvent construction from Command objects**

```
class DocumentEventFactory:
  @staticmethod
  def from_command(
    command: Command,
    document_id: UUID,
    user_id: UUID,
    server_seq: int,
  ) -> DocumentEvent:
    return DocumentEvent(
      id=uuid4(),
      document_id=document_id,
      user_id=user_id,
      sequence_number=server_seq,
      operation_type=command.operation_type,
      operation_payload=command.to_payload(),
      idempotency_key=command.idempotency_key,
      parent_event_id=command.parent_event_id,
      created_at=datetime.utcnow(),
    )
```

If `DocumentEvent` gains a new required field, update the factory in one place.

**Location 3: WebSocket message construction (server → client)**

```
class WebSocketMessageFactory:
  @staticmethod
  def operation_ack(server_seq, transformed_op) → dict

  @staticmethod
  def remote_operation(user_id, op, server_seq) → dict

  @staticmethod
  def presence_join(user_id, name, color) → dict
```

Without this, message shapes are assembled inline across `operation_handler.py`, `cursor_handler.py`, `presence_handler.py`. Renaming a field means hunting through every file.

### What goes wrong without it

Without Factory, construction logic leaks into handlers. When `DocumentEvent` gains a field, you find every constructor call and update it. The Factory is a single change point — the Open/Closed Principle in action.

### Interview framing

*"The OperationFactory uses a registry pattern — a dictionary mapping operation type strings to Command classes. The WebSocket handler calls `OperationFactory.create(raw_message)` and gets back a fully constructed, validated Command. Adding a new operation type is registering one entry in the registry. Zero handler changes. This is the Open/Closed Principle: open for extension, closed for modification."*

---

## 7. Repository Pattern

### What it is

Mediate between the domain layer and the data layer using a collection-like interface. All database access goes through repositories — services never write SQL.

### Where it lives in Docify

**Location: Every database interaction**

```
DocumentRepository:
  .get_by_id(document_id) → Document
  .list_for_user(user_id, limit, offset) → List[Document]
  .create(title, owner_id) → Document
  .update_snapshot_pointer(document_id, snapshot_id)
  .soft_delete(document_id)

DocumentEventRepository:
  .append(event: DocumentEvent) → DocumentEvent
  .get_events_after(document_id, after_seq, up_to_seq) → List[DocumentEvent]
  .get_latest_seq(document_id) → int
  .get_last_user_event(document_id, user_id) → DocumentEvent
  .find_by_idempotency_key(document_id, key) → Optional[DocumentEvent]

SnapshotRepository:
  .get_latest(document_id) → Optional[Snapshot]
  .get_at_or_before(document_id, sequence_number) → Optional[Snapshot]
  .create(snapshot: Snapshot) → Snapshot
  .mark_invalid(snapshot_id)

PermissionRepository:
  .get_role(document_id, user_id) → Optional[str]
  .grant(document_id, user_id, role, granted_by) → Permission
  .revoke(document_id, user_id)
  .list_for_document(document_id) → List[Permission]

AuditLogRepository:
  .append(log: AuditLog)
  .list_for_document(document_id, limit, cursor) → List[AuditLog]
```

Services depend only on these interfaces. Concrete implementations use `asyncpg`. Test implementations use in-memory dictionaries.

**Service layer with Repository:**

```
class DocumentOperationService:
  def __init__(
    self,
    event_repo: DocumentEventRepository,    ← interface, not concrete class
    snapshot_repo: SnapshotRepository,
    permission_repo: PermissionRepository,
  ):
    ...

  async def apply_operation(self, command, document_id, user_id):
    role = await self.permissions.get_role(document_id, user_id)
    # ... validate, transform, persist ...
    event = await self.events.append(DocumentEventFactory.from_command(...))
    return event
```

No SQL anywhere in the service. No `asyncpg` imports. No connection management.

**Cache-aside inside PermissionRepository:**

```
PostgresPermissionRepository.get_role(document_id, user_id):

  1. Check Redis: GET permission:{doc_id}:{user_id}
     → cache hit: return role  (~1ms)

  2. Cache miss: SELECT role FROM document_permissions WHERE ...
     → write to Redis with 30s TTL
     → return role  (~5ms)
```

The cache logic lives inside the Repository. The calling service doesn't know whether it got the answer from Redis or Postgres. Changing the caching strategy (different TTL, remove cache) requires zero changes to services.

### What goes wrong without it

Without Repository, services contain raw SQL. Testing requires a live database. Changing from `asyncpg` to `SQLAlchemy` means modifying every service. New caching requirements scatter Redis calls across every file that queries permissions.

### Interview framing

*"Every database interaction goes through a Repository. Services depend on repository interfaces. This gives three things: (1) testability — swap Postgres for an in-memory implementation in tests; (2) changeability — swapping asyncpg for SQLAlchemy touches only repository implementations; (3) cache encapsulation — PermissionRepository transparently checks Redis before Postgres, and the service calling it has no idea. The service calls `get_role()` — where that data came from is the repository's concern."*

---

## 8. Dependency Injection

### What it is

Objects receive their dependencies from the outside rather than creating them internally. The component declares what it needs; something else provides it.

### Where it lives in Docify

**Location: Every service, handler, and repository**

```
WITHOUT DI (tight coupling):

class OperationHandler:
  def __init__(self):
    self.db       = asyncpg.create_pool(DATABASE_URL)   ← hardcoded
    self.redis    = Redis(REDIS_URL)                    ← hardcoded
    self.strategy = RichTextOTStrategy()                ← hardcoded

Problems:
  - Can't test without real Postgres and Redis
  - Can't swap OT strategy without editing the class
  - DATABASE_URL hardcoded — config changes require code changes


WITH DI (loose coupling):

class OperationHandler:
  def __init__(
    self,
    event_repo:         DocumentEventRepository,   ← injected
    transform_strategy: TransformStrategy,         ← injected
    redis_publisher:    RedisPublisher,            ← injected
    audit_repo:         AuditLogRepository,        ← injected
  ):
    ...
```

**FastAPI's built-in DI system (Depends)**

```
Dependency graph:

get_db_pool()            → AsyncpgPool (singleton)
    ↓
get_event_repo()         → PostgresEventRepository(pool)
    ↓
get_transform_strategy() → RichTextOTStrategy() (singleton)
    ↓
get_operation_handler()  → OperationHandler(event_repo, strategy, ...)
    ↓
ws_endpoint(handler = Depends(get_operation_handler))
```

The endpoint declares what it needs via `Depends(...)` — it never calls constructors.

**DI enables the other patterns:**

```
Strategy is only swappable because of DI:
  Production: OperationHandler(transform_strategy=RichTextOTStrategy())
  Test:       OperationHandler(transform_strategy=MockTransformStrategy())
  Future:     OperationHandler(transform_strategy=CRDTStrategy())

Repository is only testable because of DI:
  Production: DocumentOperationService(event_repo=PostgresEventRepository(pool))
  Test:       DocumentOperationService(event_repo=InMemoryEventRepository())
              ← no database, runs in milliseconds

Observer subscriptions are only configurable because of DI:
  Production: RedisSubscriber(connection_manager=ProductionConnectionManager())
  Test:       RedisSubscriber(connection_manager=MockConnectionManager())
```

**Configuration as a dependency:**

```
class Settings(BaseSettings):
  DATABASE_URL:         str
  REDIS_URL:            str
  JWT_SECRET:           str
  SNAPSHOT_INTERVAL:    int = 100
  PERMISSION_CACHE_TTL: int = 30

settings = Settings()  ← reads from environment variables

# Injected into repositories and services — never accessed globally
PostgresEventRepository(database_url=settings.DATABASE_URL)
```

### What goes wrong without it

Without DI, global state proliferates — `db = asyncpg.create_pool(...)` at module level, imported everywhere. Testing requires environment variables and live infrastructure. Swapping implementations requires editing source files. Configuration changes require code changes.

### Interview framing

*"DI is what makes all the other patterns actually work. Strategy is only swappable if the thing using it receives it rather than instantiating it. Repository is only testable if services receive it rather than creating connections themselves. FastAPI's `Depends` system gives us a built-in DI container — I declare what each endpoint needs, and FastAPI resolves the dependency graph at request time. In tests, I pass a different object to the constructor. There's no global state, no mocking of module-level imports, no patching."*

---

## 9. How the Patterns Compose

The real power is not each pattern in isolation — it's how they interact:

```
WebSocket message arrives
         │
         ▼
OperationFactory.create(msg)         ← FACTORY constructs Command
         │
         ▼
command.validate()                   ← COMMAND validates itself
         │
         ▼
OperationHandler.handle(command)     ← DI-injected handler
         │
         ├── permission_repo.get_role()      ← REPOSITORY (cache-aside)
         │
         ├── transform_strategy.transform()  ← STRATEGY (OT algorithm)
         │
         ├── event_repo.append(              ← REPOSITORY
         │     DocumentEventFactory.from_command()   ← FACTORY
         │   )
         │
         ├── redis_publisher.publish()       ← triggers OBSERVER fan-out
         │
         └── return OPERATION_ACK           ← COMMAND carries ACK data
```

One incoming WebSocket message flows through Factory → Command → DI-resolved Handler → Strategy → Repository → Factory → Observer. Each pattern solves exactly one problem. No pattern is doing another's job.

---

## 10. Interview Questions This Phase Addresses

**"What design patterns did you use and why?"**
Never list them. Narrate: *"Every user operation is a Command object. The factory constructs it. The handler processes it using a pluggable Strategy for OT. The repository persists it without the handler knowing the database exists. The result is published to an Observer chain that fans out to clients. DI wires all of this together so every component is independently testable."*

**"How would you add a new operation type — say, inserting a table?"**
Register `TableInsertCommand` in the factory's registry. Implement `.execute()`, `.inverse()`, `.to_event()`. Register the OT transformation rule in the Strategy. Zero changes to the handler, repository, WebSocket layer, or any existing operation. Open/Closed Principle delivered by Factory + Command + Strategy.

**"How do you test the OT algorithm in isolation?"**
The transform strategy is injected. Construct `OperationHandler(transform_strategy=RichTextOTStrategy(), event_repo=InMemoryEventRepository(), ...)`. Call `.handle(command)`. Assert the output. No database, no Redis, no WebSocket. Strategy + DI make the algorithm independently unit-testable.

**"How do you swap Postgres for a different database?"**
Implement a new class satisfying `DocumentEventRepository` interface. Inject it via DI. Zero changes to any service or handler.

**"What's the difference between Factory and DI?"**
Factory decides *what* to create at runtime based on data (an operation type string → a Command class). DI decides *what* to inject at construction time based on configuration (which repository implementation to use). Factory is for polymorphic construction driven by runtime data. DI is for wiring components based on environment and configuration.

**"Why not use global singletons for the repository and Redis client?"**
Global singletons make tests impossible without patching module-level imports — fragile, order-dependent, parallel-unsafe. They also make it impossible to run the same code against different databases in the same process. DI gives explicit, visible wiring: you can read a test setup and immediately know what every component is talking to.
