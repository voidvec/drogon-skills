---
name: drogon-gen-rate-limiter
description: Use when you need drogon rate limiting / anti-abuse, Hodor plugin configuration, a custom 429 rejection response, or a programmatic RateLimiter.
license: MIT
---

# drogon-gen-rate-limiter

Generate drogon rate limiting solutions: Hodor plugin configuration or programmatic RateLimiter code.

## Use cases

When you need API rate limiting or anti-abuse (site-wide quotas, per-IP/per-user tightening, brute-force protection on sensitive routes), a unified JSON error envelope for 429 responses, or Redis distributed rate limiting for multi-instance deployments, use this skill to generate configuration and code whose fields and APIs were verified against the v1.9.14 source.

## Input parameters

- `scope`: rate limiting scope — `global` (site-wide) / `ip` (by source IP) / `user` (by user or session) / `route` (tighten specific routes)
- `algorithm`: rate limiting type — `fixed_window` (fixed window) / `sliding_window` (sliding window) / `token_bucket` (token bucket, default)
- `capacity`: maximum requests allowed per time unit (required; 0 means no limiting)
- `time_unit`: time unit in seconds (default `60`)
- `routes`: list of path regexes to tighten, e.g. `^/oauth2/login` (optional)
- `custom_reject`: whether to customize the 429 response (default `true`; generates a unified error envelope + CORS headers)
- `multi_instance`: switch to Redis distributed rate limiting for multi-instance deployments (default `false`)

## Output

1. The Hodor plugin segment of the config.json `plugins` array (including sub_limits tiered quotas)
2. `setRejectResponseFactory` custom 429 response code (unified error JSON envelope + CORS headers preserved)
3. When needed: a Filter-embedded `RateLimiter`/`SafeRateLimiter` template, or Redis INCR+EXPIRE distributed rate limiting

## Examples

```
/drogon-gen-rate-limiter scope=ip algorithm=token_bucket capacity=30 time_unit=60 routes=^/api/pay/.*
/drogon-gen-rate-limiter scope=route capacity=3 routes=^/oauth2/login custom_reject=true
```

## Reference files

See `references/code-guide.md` for the detailed implementation guide (covering the three-option comparison, the Hodor field source-verification table, and the Forbidden Patterns). Read it before generating code.
