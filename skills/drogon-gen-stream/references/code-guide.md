# drogon-gen-stream Implementation Guide

All APIs are checked against the drogon v1.9.14 source; citations use the "file:line" format, with the drogon repo root (lib/, trantor/, examples/) as the baseline directory.

## 1. Input validation

- Input: `direction` (upload/download), `route`, `size_hint`, `multipart`, `save_dir`; missing `direction` or `route` is an error. Streaming applies only when at least one of these holds, otherwise switch to drogon-gen-file-upload (MultiPartParser buffers the entire body into memory): estimated body > 10MB or GB scale; memory-sensitive (many concurrent uploads); need to process while receiving (persist to disk / re-save / hash).
- Prerequisite for streaming upload: call `app().enableRequestStream()` in the startup chain (HttpAppFramework.h:1653), otherwise you get no stream.
- Content-Length pre-check: right after parsing headers the framework compares the declared length against `getClientMaxBodySize()` and answers 413 directly on excess; this applies to streaming too (HttpRequestParser.cc:277-282); inside the handler you can use `req->getRealContentLength()` (HttpRequest.h:190-195) to reject oversized uploads early.

## 2. Streaming upload

### 2.1 Obtaining the stream object

- A streaming handler takes one extra `RequestStreamPtr &&stream` parameter, injected by the framework via `internal::createRequestStream(req)` (HttpBinder.h:369-374).
- `internal::createRequestStream(req)` (RequestStream.h:47) returns **nullptr** when enableRequestStream is not enabled (RequestStream.cc:84-93); you must null-check before `stream->setStreamReader(reader)` (RequestStream.h:40).
- **`req->setStreamReader()` does not exist**: HttpRequest.h has no streaming interface at all (fully searched, no such declaration); the reader can only be attached to the RequestStreamPtr; calling `req->setStreamReader(...)` directly is a compile error.

### 2.2 Three-callback model

`newReader(dataCb, finishCb)` (RequestStream.h:102-103): dataCb is onStreamData, signature `void(const char*, size_t)` (RequestStream.h:95); finishCb is onStreamFinish, signature `void(std::exception_ptr)` (RequestStream.h:96), fired exactly once; a non-null ex means failure.

`newMultipartReader(req, headerCb, dataCb, finishCb)` (RequestStream.h:110-114): headerCb signature `void(MultipartHeader)`, fired at the start of each part (fields name/filename/contentType, RequestStream.h:29-34); in dataCb **length==0 means the current file ends** (MultipartStreamParser.cc:215); finishCb receives a runtime_error exception when the multipart data is invalid/incomplete (RequestStream.cc:155-190).

### 2.3 Discipline

- dataCb/headerCb run on the event loop thread; synchronous blocking (fsync, long locks, sleep) is forbidden.
- Both the success and exception paths of finishCb must **call callback exactly once** (discipline A.1); see examples/async_stream/main.cc:65-92.
- In the exception branch catch `StreamError` and distinguish by `code()`: kBadRequest = parse failure (HttpServer.cc:200-201), kConnectionBroken = client disconnect (HttpServer.cc:150-153); enum defined at RequestStream.h:50-55.
- setStreamReader takes effect only on the first call (RequestStream.cc:44-49); if never set, a NullReader is installed at destruction and all data is silently discarded (RequestStream.cc:30-42).

## 3. Streaming download / chunked response

Source-checked conclusion: HttpResponse.h has exactly two streaming construction APIs; there is no other entry point such as beginChunkedResponse or CallbackHandler.

### 3.1 newStreamResponse — synchronous pull-style (HttpResponse.h:526-531)

The callback signature is `std::size_t(char *buf, std::size_t len)`: write at most len bytes into buf and return the actual byte count, **returning 0 ends the stream**; afterwards drogon calls it once more with nullptr for cleanup (HttpResponse.h:510-516). With keep-alive and no Content-Length set, Transfer-Encoding: chunked is applied automatically (HttpResponse.h:511-512). Suitable for on-demand reads from a file/pipe.

### 3.2 newAsyncStreamResponse — asynchronous push-style (HttpResponse.h:547-549)

- The callback signature is `void(ResponseStreamPtr)` (unique_ptr, HttpResponse.h:114); once you hold the stream object you can send from any thread.
- `send(const std::string&) -> bool`: assembles the chunked frame automatically (HttpResponse.h:87-97); false = the connection is closed and you should stop; `close()` sends the terminating block `0\r\n\r\n` and closes (HttpResponse.h:99-108); call it proactively after sending everything, do not rely on the destructor (HttpResponse.h:82-85).
- Always chunked; for slow clients on long transfers pass disableKickoffTimeout=true (HttpResponse.h:543-545).

### 3.3 Headers and memory

- Set Content-Type with `setContentTypeCode` / `setContentTypeCodeAndCustomString` (examples/async_stream/main.cc:44-45); large files should call `resp->setAllowCompression(false)` (HttpResponse.h:165) — compression would introduce whole-body buffering.

## 4. Backpressure and rate limiting

The source has no explicit pause/resume backpressure API: the underlying AsyncStream::send only returns false when the connection is closed; write saturation is backpressured indirectly by TCP congestion control (trantor/net/AsyncStream.h:36-41). Application-level strategy:

- Chunk 64KB-1MB: chunks too small make chunked-frame overhead large, chunks too large consume event loop time slices; check the return value on every send, and on false stop immediately and close().
- Use `runEvery` (trantor EventLoop.h:194) to send in batches on a timer for rate limiting, and cancel with `invalidateTimer` (EventLoop.h:222) when done; on the upload side dataCb should only write sequentially to disk, never fsync per chunk.

## Forbidden Patterns

1. `req->setStreamReader(...)`: the API does not exist, compile error; only `stream->setStreamReader(reader)` is valid.
2. Not calling callback in the finish exception branch, or calling callback early inside dataCb: violates the exactly-once discipline.
3. Synchronous blocking inside onStreamData/dataCb (fsync, sleep, long locks): blocks the event loop and drags down every connection on the same loop.
4. Relying on MultiPartParser for GB-scale uploads: the whole body is buffered into memory.
5. A streaming download that reads the whole file into memory with readFileSync before setBody; forgetting `enableRequestStream()` and not null-checking stream (null-pointer crash).

## Minimal example A: multipart streaming upload persisted to disk

```cpp
app().registerHandler(  // streaming upload: persist multipart to disk while receiving
    "/stream_upload",
    [](const HttpRequestPtr &req,
       RequestStreamPtr &&stream,  // injected by the framework once enableRequestStream is on
       std::function<void(const HttpResponsePtr &)> &&callback) {
        if (!stream)  // createRequestStream returns nullptr when not enabled; must null-check
        {
            auto resp = HttpResponse::newHttpResponse();
            resp->setStatusCode(k400BadRequest);
            return callback(resp);  // the null-stream path also calls callback exactly once
        }
        auto isFile = std::make_shared<bool>(false);
        auto file = std::make_shared<std::ofstream>(  // server-side random name, prevents path traversal
            "uploads/" + drogon::utils::genRandomString(32),
            std::ios::trunc | std::ios::binary);
        stream->setStreamReader(RequestStreamReader::newMultipartReader(req,
            [isFile](MultipartHeader &&h) { *isFile = !h.filename.empty(); },
            [file, isFile](const char *data, size_t length) {
                if (length == 0)  // current file ends (MultipartStreamParser.cc:215)
                {
                    file->flush();
                    file->close();
                    return;
                }
                if (*isFile)  // skip ordinary form fields
                    file->write(data, length);  // sequential writes; no fsync / no blocking the event loop
            },
            [file, cb = std::move(callback)](std::exception_ptr ex) {
                auto resp = HttpResponse::newHttpResponse();
                if (ex)  // the exception path likewise calls callback exactly once (A.1)
                {
                    try { std::rethrow_exception(std::move(ex)); }
                    catch (const StreamError &e) { LOG_ERROR << e.what(); }
                    resp->setStatusCode(k400BadRequest);
                }
                else { resp->setBody("saved\n"); }
                cb(resp);
            }));
    },
    {Post});
```

## Minimal example B: streaming file download (chunked, timer-based rate limiting)

```cpp
app().registerHandler(  // streaming download: 64KB chunks, never read fully into memory
    "/stream_download",
    [](const HttpRequestPtr &,
       std::function<void(const HttpResponsePtr &)> &&callback) {
        auto resp = HttpResponse::newAsyncStreamResponse(
            [](ResponseStreamPtr ptr) {
                auto stream = std::shared_ptr<ResponseStream>(std::move(ptr));  // convert to shared so the timer can hold it
                auto file = std::make_shared<std::ifstream>("uploads/big.bin", std::ios::binary);
                auto loop = app().getLoop();
                auto id = std::make_shared<trantor::TimerId>(0);  // namespace-level alias from trantor/net/EventLoop.h:40, not a nested type of EventLoop
                *id = loop->runEvery(0.02, [stream, file, loop, id] {  // ≈3MB/s rate limit
                    std::string chunk(64 * 1024, '\0');  // 64KB (recommended 64KB-1MB)
                    file->read(chunk.data(), chunk.size());
                    chunk.resize(file->gcount());
                    if (chunk.empty() || !stream->send(chunk))  // EOF or connection closed
                    {
                        stream->close();  // sends the terminating 0\r\n\r\n (HttpResponse.h:99)
                        loop->invalidateTimer(*id);  // EventLoop.h:222
                    }
                });
            },
            true);  // disableKickoffTimeout=true: prevent kick on long transfers (HttpResponse.h:543)
        resp->setContentTypeCode(CT_APPLICATION_OCTET_STREAM);
        resp->setAllowCompression(false);  // no compression (HttpResponse.h:165)
        resp->addHeader("Content-Disposition", "attachment; filename=\"big.bin\"");
        callback(resp);
    });
```
