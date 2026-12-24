# drogon-gen-redis-config Implementation

## Input Parsing

Extract from user input:
- `name`: client name (default `default`)
- `host`: Redis host address (default `127.0.0.1`)
- `port`: Redis port (default 6379)
- `username`: username (default empty)
- `passwd`: password (default empty)
- `db`: database number (default 0)
- `is_fast`: whether to use fast mode (default `false`)
- `connection_number`: connection count (default 1)
- `timeout`: timeout (default `-1.0`)

## Configuration Templates

```json
{
  "name": "${name}",
  "host": "${host}",
  "port": ${port},
  "username": "${username}",
  "passwd": "${passwd}",
  "db": ${db},
  "is_fast": ${is_fast},
  "connection_number": ${connection_number},
  "timeout": ${timeout}
}
```

## File Generation

1. Replace the template variables with the actual values
2. Generate the `redis_clients` fragment (the user must manually embed it into `config.json`)

## Key-Name Discipline

- **Forbidden** wrong key names: `password` (correct `passwd`), `database` (correct `db`).
- **Forbidden**: writing `port` as a string (it must be an integer).
- The `username` field exists for Redis 6.0+ ACL support; leave it empty on earlier versions.
- Key names and values must strictly match the template above (source `ConfigLoader.cc:632-664`).
- The exact key-name block is `loadRedisClients` (`ConfigLoader.cc:626-666`). Two fallback keys are accepted but **not recommended** for proactive generation: `password` as the fallback when `passwd` is empty (`ConfigLoader.cc:636-639`), and `number_of_connections` as the fallback when `connection_number` is 1 (`ConfigLoader.cc:640-644`) — the same applies to DB clients (`ConfigLoader.cc:553-561`).
- A client with `is_fast: true` can **only** be obtained via `getFastRedisClient()`; a `timeout` of zero or negative means no timeout (`config.example.json:98-106`).

## Headers and Namespaces (verified against the v1.9.14 sources)

```cpp
#include <drogon/nosql/RedisClient.h>        // class: drogon::nosql::RedisClient
#include <drogon/nosql/RedisResult.h>        // drogon::nosql::RedisResult (RedisResult.h)
#include <drogon/nosql/RedisException.h>     // drogon::nosql::RedisException (RedisException.h)
#include <drogon/nosql/RedisSubscriber.h>    // drogon::nosql::RedisSubscriber (RedisSubscriber.h)
```

- **Forbidden**: `#include <drogon/redis/RedisClient.h>` (that path does not exist); the real header is at `nosql_lib/redis/inc/drogon/nosql/RedisClient.h`.
- Type alias: `RedisClientPtr = std::shared_ptr<RedisClient>` (`RedisClient.h:357`).
- Callback types (write lambdas with these signatures in generated code):
  - `RedisResultCallback = std::function<void(const RedisResult &)>` (`RedisResult.h:127`)
  - `RedisExceptionCallback = std::function<void(const RedisException &)>` (`RedisException.h:67`)

## Full execCommandAsync Pattern

### Client acquisition

```cpp
// Callable only after the framework run() (stated explicitly in the HttpAppFramework.h:1424-1428 comment)
drogon::nosql::RedisClientPtr client = drogon::app().getRedisClient();            // name="default"
drogon::nosql::RedisClientPtr fast  = drogon::app().getFastRedisClient("cache"); // is_fast client
```

Signatures: `getRedisClient(const std::string &name = "default")` / `getFastRedisClient(const std::string &name = "default")` (`HttpAppFramework.h:1429`/`:1437`).
**Forbidden**: calling `getRedisClient` for a name never configured in `redis_clients` — the manager's internal `operator[]` inserts a null-pointer entry, and dereferencing it during exit teardown crashes (a pitfall recorded in pay-plugin comments from real testing). Optional dependencies must check the configuration before querying.

### Command + dual-callback template

```cpp
client->execCommandAsync(
    [](const drogon::nosql::RedisResult &r) {
        LOG_DEBUG << "redis reply: " << r.getStringForDisplaying();
    },
    [](const drogon::nosql::RedisException &e) {
        LOG_ERROR << "redis error: " << e.what();
    },
    "get %s",
    key.c_str());
```

Signature: `execCommandAsync(RedisResultCallback &&, RedisExceptionCallback &&, std::string_view command, ...) noexcept` (`RedisClient.h:128-131`).
- The exception type received by the failure callback is **`RedisException`** (not `DrogonDbException` — that is the ORM-layer exception base class; the Redis namespace does not have it).
- `execCommandSync` does exist (`RedisClient.h:162-201`), but internally it blocks on `promise/future` (`:200` `prom.get_future().get()`) — **Forbidden** on an event loop thread, or you get deadlock/stalls.

### Placeholder format semantics (injection prevention)

The command string is formatted via hiredis' `redisvFormatCommand` (`RedisConnection.h:76-80` `getFormattedCommand`); placeholder semantics:

| Placeholder | Argument | Notes |
|--------|------|------|
| `%s` | `const char*` (NUL-terminated string) | values containing `\0` get truncated |
| `%b` | `const void*` + `size_t`, two arguments | **binary-safe**, encoded by length |
| `%d` and other integer forms | integer | printf semantics |

- **Forbidden**: `sprintf`-ing / concatenating user input into the command string (Redis injection); you **must** pass arguments via placeholders: `execCommandAsync(ok, err, "set %s %s", key.c_str(), val.c_str())`.
- Binary values (serialized blobs, cryptographic keys) use `%b`: `execCommandAsync(ok, err, "set %s %b", key.c_str(), data.data(), data.size())`.
- On an illegal format hiredis returns -2, which drogon converts into a `RedisException` (`kInternalError` / bad format, `RedisConnection.h:76-87`) delivered through the failure callback.

## Subscription Pattern (real API)

The subscription entry point is `RedisClient::newSubscriber()` (`RedisClient.h:210`, comment: creates a **new connection dedicated to subscription commands**, managed by that RedisClient). **There is no** API such as `subscribeAsync` / `newSubscription`.

```cpp
auto subscriber = client->newSubscriber();   // std::shared_ptr<RedisSubscriber>

subscriber->subscribe("orders.events",
    [](const drogon::nosql::RedisResult &msg) {
        // Message callback: fires on the IO loop thread of that subscription connection
        // No blocking, no long computations — they would stall subsequent message dispatch on that connection
        LOG_DEBUG << "received: " << msg.getStringForDisplaying();
    });

// Pattern subscription / unsubscription
subscriber->psubscribe("orders.*", onMsg);     // RedisSubscriber.h:42-44
subscriber->unsubscribe("orders.events");      // RedisSubscriber.h:53
subscriber->punsubscribe("orders.*");          // RedisSubscriber.h:56
```

- Signatures: `subscribe(channel, RedisMessageCallback &&)` / `psubscribe(pattern, cb)` / `unsubscribe(channel)` / `punsubscribe(pattern)` (`RedisSubscriber.h:38-56`).
- Multiple `subscribe` calls on the same channel are legal: callbacks fire in subscription order, and one `unsubscribe` removes them all (`RedisSubscriber.h:34-36` comment).
- **unsubscribe leak-prevention discipline**: a subscription holds the connection until `unsubscribe()` is called, or both the subscriber and the RedisClient that created it are destroyed (`RedisSubscriber.h:26-28`, verbatim). A class holding a subscriber **must** call `unsubscribe()` on every active channel in its destructor / `shutdown()` as a safety net; **Forbidden**: "subscribe and then drop the subscriber pointer".

## Coroutines (execCommandCoro)

```cpp
#include <drogon/drogon.h>   // the USE_COROUTINE macro must be defined at compile time

drogon::Task<> readCache(std::string key)
{
    try
    {
        auto client = drogon::app().getFastRedisClient();
        auto result = co_await client->execCommandCoro("get %s", key.c_str());
        LOG_DEBUG << result.getStringForDisplaying();
    }
    catch (const drogon::nosql::RedisException &e)
    {
        LOG_ERROR << "redis error: " << e.what();
    }
}
```

Signature: `execCommandCoro(std::string_view command, Arguments... args)` returns `internal::RedisAwaiter`; `co_await` yields a `RedisResult`, and exceptions are thrown through `co_await` (`RedisClient.h:274-288`; official comment example at `:262-272`). Transactions have the corresponding `newTransactionCoro()` (`RedisClient.h:308-311`).

## Common Command Cheat Sheet (execCommandAsync form)

```cpp
// GET
client->execCommandAsync(ok, err, "get %s", key.c_str());

// SET + TTL (expiry in one step)
client->execCommandAsync(ok, err, "set %s %s ex %d", key.c_str(), val.c_str(), 300);

// INCR
client->execCommandAsync(
    [](const drogon::nosql::RedisResult &r) {
        long long n = r.asInteger();      // read an integer from the result
    },
    err, "incr %s", counter.c_str());

// EXPIRE (seconds; for millisecond precision use pexpire + a millisecond value)
client->execCommandAsync(ok, err, "expire %s %d", key.c_str(), 300);

// DEL (variable key count via multiple %s)
client->execCommandAsync(ok, err, "del %s %s", k1.c_str(), k2.c_str());
```

Note: `asInteger()` availability is governed by the `RedisResult.h` interface; if a value written via SET may contain `\0` or arbitrary bytes, switch to the `%b` binary-safe placeholder.

## Runtime Usage Discipline (remind the user when generating configuration)

- **Singleton**: obtain the client via `app().getRedisClient()`; **Forbidden**: manual `std::make_shared<RedisClient>(...)` (the framework already creates the singletons at startup).
- **All commands go through `execCommand*`**: `RedisClient` has **no** command-named member methods like `set` / `get` / `lpush`. Against the public interface of `nosql_lib/redis/inc/drogon/nosql/RedisClient.h`, there are only `execCommandAsync`(:128) / `execCommandSync`(:163 and :176, two overloads) / `newSubscriber`(:210) / `newTransaction`(:219) / `newTransactionAsync`(:229) / `setTimeout`(:242) / `closeAll`(:250) / `execCommandCoro`(:275) / `newTransactionCoro`(:308). Writing `client->get("k")` fails to compile <!-- fact-guard-waived:client->get( -->; command names must be passed in as string arguments.
- **Async by default**: on an event loop thread use only `execCommandAsync(successCb, failureCb, "CMD", args...)` or the coroutine `execCommandCoro`. **`execCommandSync` is blocking** (`RedisClient.h:163,176`) — calling it on an IO loop thread pins every connection on that loop; it is only for non-loop threads.
- **Error handling**: `RedisException` arrives via the failure callback; **Forbidden**: ignoring it — in the failure callback invoke `callback` with an error response + `LOG_ERROR` to ensure a response is sent.
- **Subscription leak prevention** (`RedisSubscriber`): after `subscribe()` you **must** call `unsubscribe()` at the right time, otherwise resources leak (source `RedisSubscriber.h:26-28`: "until unsubscribe() is called ... or the subscriber/RedisClient who creates it no longer exists"). The subscriber's destructor should call `unsubscribe()` as a safety net.

## Forbidden Patterns

- **Forbidden** wrong key names: `password` (should be `passwd`), `db_name` / `database` (should be `db`), a misplaced `host` / `port` hierarchy.
- **Forbidden**: manual `std::make_shared<RedisClient>(...)` — use the `app().getRedisClient()` singletons.
- **Forbidden**: inventing APIs — there are no command-style methods such as `client->get(...)` / `client->set(...)`, and no bare `execCommand<T>(...)` overload <!-- fact-guard-waived:client->get( --> <!-- fact-guard-waived:client->set( --> <!-- fact-guard-waived:execCommand< -->; the only entry points are `execCommandAsync` / `execCommandSync<T>` / `execCommandCoro`.
- **Forbidden**: `execCommandSync` on an event loop thread — it is a blocking call and starves every connection on that loop.
- **Forbidden**: omitting the failure callback — `RedisException` arrives via the failure callback; you must invoke `callback` with an error response + `LOG_ERROR`.
- **Forbidden**: subscribing without ever calling `unsubscribe()` (resource leak); the subscriber's destructor should call it as a safety net.
- **Forbidden**: blocking Redis operations on an event loop thread — every Redis call in this project must be async.
- **Forbidden**: concatenating user input directly into a command string; pass arguments as a list, and use `%b` for binary safety.

## Error Handling

- `port` is not a valid port number: return an error message
- `db` is not a valid database number: return an error message
- Configuration format error: return an error message
