---
name: drogon-gen-session-auth
description: Use when implementing login / logout / auth checks based on the drogon Session (including session fixation protection and cookie security) to generate handler code.
license: MIT
---

# drogon-gen-session-auth

Generates login / logout / auth handler code based on the drogon `Session`.

## When to use

When you need to implement user login, logout, or session-based access control, use this skill to generate code that follows the drogon session discipline (group M).

## Input parameters

- `route`: route path (e.g. `/login`, `/logout`)
- `auth_mode`: mode (`login`, `logout`, `check`)
- `user_field`: session key for the user id (optional, default `userId`)

## Output

1. lambda route handler (using `app().registerHandler`)
2. Correct session read/write (`getOptional` / `insert` / `modify`)
3. `changeSessionIdToClient()` after successful login to prevent fixation
4. Startup chain `enableSession(timeout)` reminder

## Example

```
/drogon-gen-session-auth route=/login auth_mode=login
```

## Reference files
See `references/code-guide.md` for the detailed implementation guide (input validation, code templates, Forbidden Patterns). Read it before generating code.
