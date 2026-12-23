---
name: drogon-gen-monitoring
description: Use when you need Prometheus metrics integration (Counter/Gauge/Histogram or custom business monitoring); generates PromExporter configuration and metric collection code.
license: MIT
---

# drogon-gen-monitoring

Generate drogon Prometheus monitoring integration code (PromExporter plugin configuration + Counter/Gauge/Histogram collection + hot-path atomic supplements).

## Use cases

When you need to expose Prometheus metrics for a service (request counts, latency distributions, business state values), or add lightweight business counters on high-frequency hot paths, use this skill to generate configuration and code verified against the drogon v1.9.14 source.

## Input parameters

- `metrics`: metric definitions, format `name:type`, comma-separated for multiple entries (types counter/gauge/histogram)
- `labels`: list of label names (e.g. `method,path`, optional; method,path recommended for latency metrics)
- `collect_point`: collection point, `middleware` (global request statistics) / `handler` (inside business code) / `advice` (PostHandling hook), default `handler`
- `path`: metric exposure path (default `/metrics`)
- `hot_path`: high-frequency hot-path flag (when `true`, switches to the atomic counter supplement pattern, optional)

## Output

1. The PromExporter plugin segment of config.json (path + collectors array: name/help/type/labels)
2. Collection code: the complete `getCollector<T>(name)->metric({label values})->increment/set/observe` call chain (including exception handling and null checks)
3. Latency-collection middleware template (the PromStat pattern from the official prometheus_example, including route mounting)
4. Supplement for high-frequency paths: std::atomic counters + Prometheus text export (the pay-plugin pattern)

## Examples

```
/drogon-gen-monitoring metrics=http_requests_total:counter,http_request_duration_seconds:histogram labels=method,path collect_point=middleware
```

## Reference files
See `references/code-guide.md` for the detailed implementation guide (covering metric selection, PromExporter configuration, collection templates, the Forbidden Patterns, and a minimal runnable example). Read it before generating code.
