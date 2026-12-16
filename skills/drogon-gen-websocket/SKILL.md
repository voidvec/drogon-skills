---
name: drogon-gen-websocket
description: Use when you need a drogon WebSocket server / push / broadcast / connection management; generates WebSocketController code with heartbeats and cross-loop discipline.
license: MIT
---

# drogon-gen-websocket

Generates drogon WebSocket long-connection server code (client briefly covered).

## When to use

Use when you need server-initiated push, chat-room broadcast, bidirectional real-time communication (IM/quotes/collaboration), or per-connection state management. Macros and method signatures are all checked against the v1.9.13 source; group A/B discipline (do not block the event loop, lock cross-loop shared state) applies to WS as well.

## Input parameters

- `scene`: business scenario — `chat` (chat room/rooms) / `push` (server push) / `duplex` (bidirectional communication)
- `path`: WS route (e.g. `/chat`; `WS_PATH_ADD` adds no class-name prefix)
- `broadcast`: whether broadcast is needed (default `false`; `true` uses the `PubSubService` template)
- `state`: connection state storage — `context` (default, per-connection) / `map` (userId→conn registry, needs locking)
- `client`: whether to include a client example (default `false`)
- `heartbeat`: heartbeat interval (optional; the framework pings automatically every 30 seconds by default, usually leave unchanged)

## Output

1. `WebSocketController<T>` complete skeleton: `handleNewConnection`/`handleNewMessage`/`handleConnectionClosed` + `WS_PATH_LIST_BEGIN`/`WS_PATH_ADD`/`WS_PATH_LIST_END` macro registration
2. Connection state binding (`setContext` storing userId etc.) and broadcast implementation (`PubSubService` or a locked connection table)
3. Message type branching (Text/Binary/Ping/Pong/Close) and heartbeat notes
4. Optional: `WebSocketClient::newWebSocketClient` minimal client example

## Example

```
/drogon-gen-websocket scene=chat path=/chat broadcast=true
/drogon-gen-websocket scene=push path=/ws state=map client=true
```

## Reference files

See `references/code-guide.md` for the detailed implementation guide (input validation, controller skeleton, connection management/broadcast, message send/receive, Forbidden Patterns). Read it before generating code.
