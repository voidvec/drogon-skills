---
name: drogon-gen-file-upload
description: Use when handling file uploads (multipart parsing, type and size validation, persisting to disk, path traversal protection) to generate drogon handler code.
license: MIT
---

# drogon-gen-file-upload

Generates file upload handler code based on `MultiPartParser`.

## When to use

When you need to receive multipart/form-data file uploads, use this skill to generate code that follows the N-group discipline (parse return value, path prefix semantics, size validation, path traversal protection).

## Input parameters

- `route`: upload route (e.g. `/upload`)
- `max_files`: allowed file count (default `1`)
- `save_dir`: directory to persist to disk (optional; defaults to `getUploadPath()`)
- `max_body_size`: request body cap string (e.g. `"20M"`, optional)

## Output

1. `MultiPartParser` parsing handler (correctly checks return value 0 = success)
2. File count/size validation
3. Persist-to-disk call (`save()` or server-side rename via `saveAs`)
4. Startup chain `setClientMaxBodySize` + `setUploadPath` reminder

## Example

```
/drogon-gen-file-upload route=/upload max_files=1 max_body_size=20M
```

## Reference files
See `references/code-guide.md` for the detailed implementation guide (input validation, code templates, Forbidden Patterns). Read it before generating code.
