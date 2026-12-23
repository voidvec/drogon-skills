# drogon-gen-websocket Implementation

Targeting drogon v1.9.14; all macros/APIs are checked against the source (citations as file:line).

## 1. Input validation

1. `path` must be non-empty and start with `/`; `scene` must be one of `chat` / `push` / `duplex`.
2. **WS suitability judgment** (before writing code): client-pull only, no server-initiated push → plain HTTP suffices; one-way push, client never sends upstream → prefer SSE (drogon implements it with chunked streaming responses); only bidirectional real-time (chat/collaboration/quotes) needs WS.
3. With `state=map`, confirm `number_of_threads`: under multiple event loops the connection registry must be locked (see section 3).

## 2. Controller skeleton (source-checked)

The macros are defined in `lib/inc/drogon/WebSocketController.h:30-36` — they are `WS_PATH_LIST_BEGIN`/`WS_PATH_LIST_END`; `WS_PATH_BEGIN`, `WS_LIST_END`, `WS_CONN_LIST_BEGIN`/`WS_CONN_END` **do not exist** (repo-wide grep is empty; never write them from memory).

- `WS_PATH_ADD(path, ...)`: the first argument is the path, the rest are HTTP method constraints for the handshake request (e.g. `Get`); **no class-name prefix** (internally it calls `app().registerWebSocketController(path, ...)` directly, the opposite of `HttpController`'s `METHOD_ADD`).
- Regex routing: `WS_ADD_PATH_VIA_REGEX(regExp, ...)` (same file :31).

The real signatures of the three methods (`WebSocketController.h:53-63`) — note the message parameter is `std::string &&` (rvalue, movable), not `const std::string &`:

- `void handleNewConnection(const HttpRequestPtr &, const WebSocketConnectionPtr &)`
- `void handleNewMessage(const WebSocketConnectionPtr &, std::string &&, const WebSocketMessageType &)`
- `void handleConnectionClosed(const WebSocketConnectionPtr &)`

```cpp
#include <drogon/WebSocketController.h>
#include <drogon/PubSubService.h>
using namespace drogon;

class ChatWS : public drogon::WebSocketController<ChatWS>  // second template parameter AutoCreation defaults to true (:71)
{
  public:
    void handleNewConnection(const HttpRequestPtr &, const WebSocketConnectionPtr &) override;
    void handleNewMessage(const WebSocketConnectionPtr &, std::string &&, const WebSocketMessageType &) override;
    void handleConnectionClosed(const WebSocketConnectionPtr &) override;
    WS_PATH_LIST_BEGIN
    WS_PATH_ADD("/chat", Get);       // handshake allows GET only; the path is exactly /chat, no class-name prefix
    WS_PATH_LIST_END
  private:
    PubSubService<std::string> rooms_;  // thread-safe (internal shared_mutex)
};
```

Registration:
- **Automatic registration (default)**: with `AutoCreation=true`, the static `registrator_` runs `initPathRouting()` before main (`WebSocketController.h:121-134`); manually registering on top is **forbidden**.
- **Manual instantiation**: only when construction takes arguments — use `WebSocketController<T, false>` and create the object yourself; macro routing still applies; underneath it is `app().registerWebSocketController(path, ctrlName, constraints)` (`HttpAppFramework.h:626-629`).
- Hand-writing the 101 upgrade response is **forbidden**: `HttpResponse::newWebSocketResponse` **does not exist** in v1.9.14 (checked in HttpResponse.h and repo-wide); the handshake is completed by the framework automatically.

### Coroutine WebSocket Controller (drogon >= v1.9.14, C++20)

When `__cpp_impl_coroutine` is enabled, `WebSocketController.h:37-41, 150-269` provides `WebSocketCoroController<T, AutoCreation>` and `WS_CORO_PATH_*` macro aliases (`WS_CORO_PATH_LIST_BEGIN`, `WS_CORO_PATH_ADD`, `WS_CORO_ADD_PATH_VIA_REGEX`, `WS_CORO_PATH_LIST_END`). Override the three `Task<>` methods instead of manually calling `drogon::async_run`:

```cpp
#include <drogon/WebSocketController.h>
using namespace drogon;

class CoroChatWS : public drogon::WebSocketCoroController<CoroChatWS>
{
  public:
    Task<> handleNewConnectionCoro(const HttpRequestPtr &req,
                                   const WebSocketConnectionPtr &conn) override
    {
        try {
            // co_await async auth / DB lookup
        } catch (const std::exception &e) {
            LOG_ERROR << "ws connect error: " << e.what();
            conn->shutdown();
        }
        co_return;
    }
    Task<> handleNewMessageCoro(const WebSocketConnectionPtr &conn,
                                std::string &&message,
                                const WebSocketMessageType &type) override
    {
        try {
            if (type == WebSocketMessageType::Text) {
                // co_await async work
                conn->send(message);
            }
        } catch (const std::exception &e) {
            LOG_ERROR << "ws message error: " << e.what();
        }
        co_return;
    }
    Task<> handleConnectionClosedCoro(const WebSocketConnectionPtr &conn) override
    {
        co_return;
    }
    WS_CORO_PATH_LIST_BEGIN
    WS_CORO_PATH_ADD("/coro-chat", Get);
    WS_CORO_PATH_LIST_END
};
```

**Critical `WebSocketCoroController` caveats (source-checked, `WebSocketController.h:181-211`)**:
- **Wrap every `*Coro` body in `try/catch`**: the base class marks `handleNewMessage`/`handleNewConnection`/`handleConnectionClosed` as `final` and launches `drogon::async_run(...)` with no `try/catch` wrapper.
- **Per-connection concurrency interleaving**: every incoming event spawns a separate `drogon::async_run` task — if `handleNewMessageCoro` suspends at `co_await`, later messages or `handleConnectionClosedCoro` can run concurrently on the same connection; synchronize per-connection state explicitly.
- **`AutoCreation=false` singleton dispatch**: all three `final` overrides call `DrClassMap::getSingleInstance<T>()` rather than `this`, so `WebSocketCoroController<T, false>` with a manually constructed instance still dispatches to a default-constructed singleton of `T`.

## 3. Connection management

### Per-connection state (userId binding pattern)

```cpp
struct WsSession { std::string userId; SubscriberID subId{0}; };

void ChatWS::handleNewConnection(const HttpRequestPtr &req, const WebSocketConnectionPtr &conn)
{
    std::string userId = req->getParameter("token");   // the handshake is HTTP: parameters/headers/Session can be used for auth
    conn->setContext(std::make_shared<WsSession>());   // WebSocketConnection.h:160-173
    conn->getContextRef<WsSession>().userId = std::move(userId);  // :193-197
}
```

- All three handlers are invoked on the **event loop thread owning the connection**; that is the only safe place to modify that connection's state.
- `getContext<T>()` returns a `shared_ptr<T>`, a **null pointer** when setContext was never called (:181-185); dereferencing `getContextRef<T>()` when unset **crashes** — set first, then get. Helpers: `hasContext()` (:200) / `clearContext()` (:206).

### Thread safety of connection collections (group B discipline)

- When `number_of_threads > 1`, connections live on different loops: cross-connection registries such as `std::unordered_map<userId, WebSocketConnectionPtr>` must be protected by a `std::mutex`, with every add/remove/lookup going through the lock; better is `PubSubService<T>` (internal `shared_mutex`, `PubSubService.h:161-177`) — the official `examples/websocket_server/WebSocketServer.cc` uses exactly this pattern.
- The public `WebSocketConnection` **provides no `getLoop()`** (full check of WebSocketConnection.h; `getLoop()` exists only in `WebSocketClient.h:168`) — dispatching via `conn->getLoop()->runInLoop()` is impossible. Replacement discipline: modify context state only inside the three handlers, lock cross-connection shared structures; for cross-thread sending see below.

### Broadcast template (official PubSubService pattern)

```cpp
// subscribe inside handleNewConnection (conn captured by value into the std::function)
auto &s = conn->getContextRef<WsSession>();
s.subId = rooms_.subscribe(roomName,
    [conn](const std::string &topic, const std::string &msg) {
        if (conn->connected()) conn->send(msg);   // check before sending, avoid writing to a disconnected connection
    });
// broadcast (any thread): rooms_.publish(roomName, message);
// required inside handleConnectionClosed: rooms_.unsubscribe(roomName, s.subId);
```

- `conn->send` is cross-thread safe: trantor's `TcpConnection::send` detects a non-owning loop thread and dispatches via `queueInLoop` (`trantor/net/inner/TcpConnectionImpl.cc:460-473`); the official example relies on this behavior.
- `publish` iterates a copy-on-write snapshot of subscribers (`PubSubService.h:53-105`, drogon >= v1.9.14), so callbacks may safely `subscribe()`/`unsubscribe()` during `publish()`; an uncaught exception still interrupts the current broadcast round, so put your own `try/catch` inside the broadcast lambda.

### Heartbeat / Ping-Pong (source-checked: automatic in the framework)

- **The server needs no hand-written ping/pong**: by default an empty ping is sent automatically every 30 seconds, and a received ping is answered with a pong automatically (`WebSocketConnection.h:216-221` comment; `WebSocketConnectionImpl.cc:460-463`).
- Customization: `conn->setPingMessage(msg, interval)` (:222-224; internally `queueInLoop`, cross-thread safe); disabling: `conn->disablePing()` (:229). Control-frame (Ping/Pong/Close) payloads must be ≤125 bytes (RFC6455; asserted in `WebSocketConnectionImpl.cc:49-62`).

## 4. Sending and receiving messages

send overloads (`WebSocketConnection.h:105-128`, type defaults to `Text`):

- `send(const char *msg, uint64_t len, WebSocketMessageType type = Text)` — binary/specified length (:105-108)
- `send(std::string_view msg, WebSocketMessageType type = Text)` — text (:116-118)
- `sendJson(const Json::Value &json, WebSocketMessageType type = Text)` — send JSON directly (:126-128)

`WebSocketMessageType` (`HttpTypes.h:217-225`): `Text`/`Binary`/`Ping`/`Pong`/`Close`/`Unknown`. Branching template:

```cpp
void ChatWS::handleNewMessage(const WebSocketConnectionPtr &conn, std::string &&message,
                              const WebSocketMessageType &type)
{
    switch (type)
    {
        case WebSocketMessageType::Text:    // text business (parse JSON here)
        case WebSocketMessageType::Binary:  // binary business
            rooms_.publish(room, std::move(message));  break;
        case WebSocketMessageType::Ping:    // the framework already answers Pong automatically (cc:442-445); may go unhandled
        case WebSocketMessageType::Pong:    break;  // heartbeat receipt, usually ignored
        case WebSocketMessageType::Close:   break;  // the framework already shut down (cc:447-451); cleanup goes in handleConnectionClosed
        default: break;                     // Unknown is not delivered (cc:452-455)
    }
}
```

- Large messages: a message is delivered only after it **entirely** resides in memory (the parser has no application-layer fragmentation); the cap **is configurable** — `app().setClientMaxWebSocketMessageSize(size)` (`lib/inc/drogon/HttpAppFramework.h:1301`; member default `128 * 1024`, `lib/src/HttpAppFrameworkImpl.h:746`); in the config file it is `app.client_max_websocket_message_size`, taking a string like `"128K"` (`ConfigLoader.cc:489-497` hands it to `bytesSize()` for parsing; on parse failure `:496-497` throws `std::runtime_error("Error format of client_max_websocket_message_size")`). `bytesSize()` (`:43-107`) accepts `K/M/G/T` suffixes and pure byte counts ending in a digit (fixed in v1.9.14 `:84`; prior v1.9.13's digit whitelist missed `'6'` so `"1048576"` failed — still prefer suffixed forms like `"1M"` for portability).
  - ⚠️ This cap **limits inbound frames only**: the check sits in the `if (isMasked != 0)` branch (`lib/src/WebSocketConnectionImpl.cc:389-397`; on excess it logs `The size of the WebSocket message is too large!` and makes parse return false). Large frames the server itself `send()`s are not constrained by this value — do not treat it as a memory guard; broadcasting to N connections × large messages still amplifies memory, so push large payloads via application-layer fragmentation + `Binary`.
- Active close: `conn->shutdown(CloseCode, reason)` (graceful, sends a Close frame, :149-150; `CloseCode` enum :27-86, e.g. `kNormalClosure`=1000, `kViolation`=1008) / `conn->forceClose()` (:153).

## Forbidden Patterns

1. **Synchronous blocking inside handlers/connection callbacks** (A.3/B.1): the three handlers run on the event loop thread; synchronous DB/`sleep`/long computation drags down every connection on the same loop; push heavy work to a thread pool or coroutine.
2. **Storing raw `WebSocketConnectionPtr` without lifecycle handling**: `shared_ptr` prevents dangling, but after a connection closes the object lingers in memory and registries grow without bound; you must unsubscribe/erase in `handleConnectionClosed` and check `conn->connected()` before sending.
3. **Modifying conn's context directly from another thread**: the public API has no `getLoop()`, so you cannot dispatch back to the owning loop; read/write context only inside the three handlers (the loop thread owning the connection), and lock cross-connection shared structures. `conn->send` is the only operation callable across threads (trantor dispatches internally).
4. **Forgetting Close cleanup**: a Close frame is delivered to `handleNewMessage` as type `Close` (cc:447-451 then :458), and `handleConnectionClosed` fires for sure — a leak occurs only when neither place cleans up; the same applies to PubSubService subscriptions.
5. **Using nonexistent APIs**: `newWebSocketResponse`, `WS_CONN_LIST_BEGIN`, `conn->getLoop()`, `conn->setClosedCallBack()` are all absent from the v1.9.14 public interface (the only server-side close notification is `handleConnectionClosed`; `setCloseCallback` is an internal implementation detail).
6. **Writing macros from memory**: treating `WS_PATH_ADD` as if it took a class-name prefix, or mixing in the `HttpController` `METHOD_LIST` macro family.

## Client (brief)

Creation (`WebSocketClient.h:224-228`): `newWebSocketClient(hostString, loop = nullptr, useOldTLS = false, validateCert = true)` — `hostString` must have a `ws://`/`wss://` prefix and **contain no path** (the path goes on the request object, :203-221); there is also an `(ip, port, useSSL = false, loop = nullptr, ...)` overload (:192-198).

```cpp
auto wsPtr = WebSocketClient::newWebSocketClient("ws://127.0.0.1:8848");
auto req = HttpRequest::newHttpRequest();  req->setPath("/chat");   // the path lives on the request object (:203-221)
wsPtr->setMessageHandler([](std::string &&msg, const WebSocketClientPtr &,
                            const WebSocketMessageType &) { /* same branching as the server */ });  // :73-76
wsPtr->setConnectionClosedHandler([](const WebSocketClientPtr &) {});             // :86-87
wsPtr->connectToServer(req, [](ReqResult r, const HttpResponsePtr &,
                               const WebSocketClientPtr &wsPtr) {                 // :90-91
    if (r != ReqResult::Ok) { wsPtr->stop(); return; }   // always check Ok (HttpTypes.h:205-215)
    wsPtr->getConnection()->setPingMessage("", 2s);
    wsPtr->getConnection()->send("hello!");
});
app().run();  // loop=nullptr reuses the app main loop (official examples/websocket_client pattern)
```

When to use a dedicated event loop: when the program does not run `app().run()` (pure client thread, embedded in another framework), build your own `trantor::EventLoop` and pass it as the `loop` parameter (retrievable via `getLoop()` at :168); a client resident inside a server process should also use an independent loop, to avoid the IO loop and client dragging each other down.
