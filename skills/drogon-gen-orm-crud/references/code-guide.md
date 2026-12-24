# drogon-gen-orm-crud Implementation

## Input Parsing

Extract from user input:
- `db_type`: database type (required)
- `table_name`: table name (required)
- `operation_type`: operation type (required)
- `use_coroutine`: whether to use coroutines (default `true`)

## Parameter Mapping

| operation_type | Mapper method | Notes |
|---------------|-------------|------|
| select | `findByPrimaryKey` / `findOne` / `findBy` / `findAll` / `count` | single primary key / single row / multiple rows / whole table / count |
| insert | `insert` | insert operation |
| update | `update` / `updateBy` | update by entity / update by columns + criteria |
| delete | `deleteBy` / `deleteByPrimaryKey` | delete operation |
| batch_insert | thread pool + `execSqlSync` | batch insert (see the "Discipline" section below) |

All of the above method names were checked one by one against `orm_lib/inc/drogon/orm/Mapper.h` (declarations span lines 270-775; lines 434-532 only cover `findAll`/`count`/`findOne`/`findBy` — do not treat that range as the full table). Synchronous-version real line numbers: `findByPrimaryKey` 270, `findAll` 434, `count` 459, `findOne` 492, `findBy` 523, `insert` 552, `update` 581, `updateBy` 616, `deleteBy` 737, `deleteByPrimaryKey` 765; each also has callback-style overloads (e.g. `findByPrimaryKey` 322, `findAll` 442, `findOne` 501, `findBy` 532) and `*Future` variants (`countFuture` 481, `insertFuture` 572, `updateFuture` 603, `updateFutureBy` 649). **There is no** `findByCriteria` (0 hits in the entire tree) — do not write it out of habit from other ORMs. <!-- fact-guard-waived:findByCriteria -->

These signatures exist in both callback style (last argument `SingleRowCallback` / `MultipleRowsCallback`) and coroutine style (`CoroMapper<T>`, returning `MapperAwaiter`). **`CoroMapper<T>` method names are exactly the same as `Mapper<T>`'s** (`findByPrimaryKey` / `findOne` / `findBy` / `insert` / `update` / `updateBy` / `deleteBy` / `deleteByPrimaryKey`, see `orm_lib/inc/drogon/orm/CoroMapper.h:81,296,357,410,465,503,642,672`); **there is no** `findByCoro`-style suffix — the `*Coro` suffix appears only in `DbClient::execSqlCoro` (`DbClient.h:229`).

## Discipline (Hard Rules)

- **Never use `execSqlSync` on an event loop thread**: handlers **must** use the async methods of `Mapper<T>` / `CoroMapper<T>`; the synchronous `client->execSqlSync()` blocks the event loop thread and starves every connection on that loop. **The only exception** is batch_insert: hand the heavy work to a separate thread pool, where `execSqlSync` is allowed, then dispatch back to the connection's own loop via `runInLoop` / `queueInLoop` and call `callback` there.
- **Async callback completeness**: `execSqlAsync` must be given both the success and the failure callback; the failure callback must invoke `callback` with an error response to ensure a response is sent.
- **Prefer coroutines**: when coroutines are enabled (`USE_COROUTINE`), use the `co_await` methods of `CoroMapper<T>`, and **explicitly construct** `CoroMapper<T> mapper(client)`.
- **Transaction discipline**: a transaction returned by `newTransaction()` **auto-commits on destruction** (`TransactionImpl::~TransactionImpl`, drogon source `orm_lib/src/TransactionImpl.cc:90-141`; line 94 `if (!isCommitedOrRolledback_)` → lines 104-105 unconditionally `conn->execSql("commit", ...)`); `Transaction::commit()` is commented out (`orm_lib/inc/drogon/orm/DbClient.h:438`), and only `rollback()` survives as a usable pure-virtual interface (`:437`).
  - ⚠️ **Rollback happens ONLY via the explicit `trans->rollback()`; on exception paths you must call it explicitly in the catch block.** An exception merely destroys the `shared_ptr<Transaction>`, and destruction takes the **commit** path above — a batch write that fails midway will **commit** the portion already executed into the database. The only remedy is calling `trans->rollback()` explicitly inside the catch block (it uses `runInLoop` internally and may be called from any thread).
  - `newTransaction()` is a **blocking** wrapper: internally `std::promise` + `future.get()` waits for the `newTransactionAsync` callback (`orm_lib/src/DbClientImpl.cc:358-375`), and it throws `TimeoutError` when no connection can be obtained. **Never call it on an event loop thread** — that pins this IO loop until timeout. On loop threads use `newTransactionAsync` instead.
- **v1.9.14 ORM notes**: `SqlBinder::operator>>` now `static_assert`s on callbacks that match neither result nor exception signatures (`SqlBinder.h:382-385`); `const std::string_view` rvalues bind cleanly (`SqlBinder.h:480`); `Field` exposes column type metadata (`sqlType()`, `nativeTypeName()`, `columnLength()`, `precision()`, `scale()`, `isNullable()`, `isUnsigned()` — `Field.h:69-108`) backed by `SqlType` and `ColumnMeta` (`Result.h:38-61, 94-112`); PostgreSQL prepared-statement cache is bounded and reports typed errors.
- **Additional source-verified ORM APIs**:
  - `TransactionType` (`DbClient.h:49-55`): `Deferred` (default `BEGIN`), `Immediate` (`BEGIN IMMEDIATE`, SQLite only), `Exclusive` (`BEGIN EXCLUSIVE`, SQLite only) — passable to `newTransaction`, `newTransactionAsync`, and `newTransactionCoro`.
  - `DbClient::execSqlCoro(sql, const std::vector<T> &args)` (`DbClient.h:245-258`) for binding dynamic argument vectors in coroutines.
  - `RawParameter` (`SqlBinder.h:453-460`) for passing raw SQL parameters.

## Code Generation

Generate different code templates according to `operation_type` and `use_coroutine`:

**select + coroutine**:
```cpp
drogon::Task<HttpResponsePtr> Ctrl::get${Table}(HttpRequestPtr req, int id) {
    try {
        auto client = app().getDbClient();
        CoroMapper<${Table}> mapper(client);
        auto result = co_await mapper.findByPrimaryKey(id);
        auto resp = HttpResponse::newHttpResponse();
        resp->setBody(/* serialize result */);
        co_return resp;
    } catch (const orm::DrogonDbException &e) {
        LOG_ERROR << "DB error: " << e.base().what();
        auto resp = HttpResponse::newHttpResponse();
        resp->setStatusCode(k500InternalServerError);
        resp->setBody("DB error");
        co_return resp;
    }
}
```

**select + callback**:
```cpp
void Ctrl::get${Table}(const HttpRequestPtr &req,
                      std::function<void(const HttpResponsePtr &)> &&callback,
                      int id) {
    auto client = app().getDbClient();
    Mapper<${Table}> mapper(client);
    mapper.findByPrimaryKey(
        id,
        [callback](const ${Table} &result) {
            auto resp = HttpResponse::newHttpResponse();
            resp->setBody(/* serialize result */);
            callback(resp);
        },
        [callback](const orm::DrogonDbException &e) {
            LOG_ERROR << "DB error: " << e.base().what();
            auto resp = HttpResponse::newHttpResponse();
            resp->setStatusCode(k500InternalServerError);
            resp->setBody("DB error");
            callback(resp);
        });
}
```

**batch_insert**:
```cpp
// Remind the user: batch operations must run on a separate thread pool (never block the event loop thread).
// ⚠️ `req->getLoop()` does not compile <!-- fact-guard-waived:req->getLoop -->: HttpRequest's public interface (lib/inc/drogon/HttpRequest.h)
//    has no loop accessor at all; only the framework-internal lib/src/HttpRequestImpl.h:111 has one.
//    The public options are app().getLoop() (HttpAppFramework.h:158, main loop) and
//    app().getIOLoop(id) (:168, the id-th IO loop).
//    Note the cost: queueInLoop to the main loop ≠ the connection's own IO loop; if the response must strictly be sent
//    on the same IO loop, switch to a fully async approach (newTransactionAsync + chained execSql) and skip threads entirely.
//    Also: getEventLoopOfCurrentThread() is a nullptr source on non-loop threads — never dereference its return value
//    (trantor/net/EventLoop.h:116; the header lives in net/, not utils/).
std::thread([callback, items, loop = app().getLoop()]() {
    std::shared_ptr<orm::Transaction> trans;   // hoisted outside try so catch can still reach it for rollback
    try {
        auto client = app().getDbClient();
        trans = client->newTransaction();
        for (const auto &item : items) {
            trans->execSqlSync("INSERT INTO table (...) VALUES (...)", ...);
        }
        trans.reset();   // explicitly end the transaction: the destructor takes the commit path (see "Transaction discipline" above)

        loop->queueInLoop([callback]() {
            auto resp = HttpResponse::newHttpResponse();
            resp->setBody("batch insert success");
            callback(resp);
        });
    } catch (const orm::DrogonDbException &e) {
        // ⚠️ You must roll back explicitly: the destructor only commits; without rollback you get a half-committed write.
        //    newTransaction() itself may also throw TimeoutError (also a DrogonDbException),
        //    so check for null first here.
        if (trans)
            trans->rollback();
        loop->queueInLoop([callback]() {
            auto resp = HttpResponse::newHttpResponse();
            resp->setStatusCode(k500InternalServerError);
            resp->setBody("batch insert error");
            callback(resp);
        });
    }
}).detach();
// Reminder: the handler signature is (const HttpRequestPtr &req, std::function<void(const HttpResponsePtr &)> &&callback).
// In production, use a more robust thread-pool library and make sure the pool is cleaned up on application exit
```

## Forbidden Patterns

- **Forbidden**: calling `execSqlSync` or other synchronous SQL interfaces on an event loop thread — it starves every connection on that loop.
- **Forbidden**: writing only the success callback and omitting the failure callback; the failure callback must invoke `callback` with an error response.
- **Forbidden**: calling `callback` more than once in a single handler (check both the transaction-rollback path and the success path).
- **Forbidden**: hand-concatenating SQL strings; the `findBy` / `findOne` / `deleteBy` / `updateBy` methods of `Mapper<T>` take `Criteria` and are already parameterized.
- **Forbidden**: splitting a transaction into a chain of independent async calls whose results are never checked — a mid-way failure must roll back, and `callback` must fire exactly once.
- **Forbidden**: mixing callback-style APIs into the coroutine version and then `co_await`ing non-coroutine types; in coroutine style use the same-named methods of `CoroMapper<T>` directly (`co_await mapper.findBy(...)`), which return `MapperAwaiter`.

## Error Handling

- Invalid parameters: return a specific parameter error message
- Incompatible operation type: return an error message
- Generation failure: return an error message
