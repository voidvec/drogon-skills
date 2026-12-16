---
name: drogon-gen-stream
description: Use when streaming large uploads / GB-scale uploads / streaming downloads / chunked responses; generates streaming handler code based on RequestStream and newAsyncStreamResponse.
license: MIT
---

# drogon-gen-stream

Generates drogon streaming request and streaming response handler code (streaming large-file upload + chunked streaming download).

## When to use

Use this skill when the upload body is expected to exceed 10MB, reach GB scale, or is memory-sensitive, so MultiPartParser must not buffer it fully into memory; or when you need a chunked streaming response / large-file download. For ordinary small-file uploads use drogon-gen-file-upload.

## Input parameters

- `direction`: direction, `upload` (streaming upload) / `download` (streaming download); one or both
- `route`: route (e.g. `/stream_upload`)
- `size_hint`: estimated size (e.g. `"2G"`, used for the setClientMaxBodySize hint, optional)
- `multipart`: whether the upload is multipart/form-data (default `true`)
- `save_dir`: directory to persist to disk (upload direction, default `./uploads`, optional)

## Output

1. Upload direction: `RequestStreamPtr` null-check + `newMultipartReader`/`newReader` three-callback handler, streaming to disk without occupying memory
2. Download direction: `newAsyncStreamResponse`/`newStreamResponse` chunked response, sent in chunks
3. Startup chain `enableRequestStream` + `setClientMaxBodySize` reminder

## Example

```
/drogon-gen-stream direction=upload route=/stream_upload size_hint=2G multipart=true
/drogon-gen-stream direction=download route=/stream_download
```

## Reference files

See `references/code-guide.md` for the detailed implementation guide (source-checked API table, callback signatures, backpressure strategy, Forbidden Patterns, minimal examples). Read it before generating code.
