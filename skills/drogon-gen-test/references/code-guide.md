# drogon-gen-test Implementation

## Input parsing

Extract from user input:
- `test_name`: Test name (required)
- `test_type`: Test type (`unit`/`integration`/`async_db`, default `unit`)
- `assertions`: Assertion description (e.g. `status=200, body contains "success"`)

## Forbidden Patterns

- `done()` — **does not exist**, drogon has no async completion callback
- `ASSERT_*` — Google Test macros, not used by drogon
- `EXPECT_*` — Google Test macros, not used by drogon
- `app().createDbClient(...)` — deprecated, use `addDbClient(...)`

## Assertion macro quick reference

| Purpose | Non-fatal | Fatal | Die |
|---------|-----------|-------|-----|
| Expression true | `CHECK(expr)` | `REQUIRE(expr)` | `MANDATE(expr)` |
| Expect exception | `CHECK_THROWS(expr)` | `REQUIRE_THROWS(expr)` | `MANDATE_THROWS(expr)` |
| No exception | `CHECK_NOTHROW(expr)` | `REQUIRE_NOTHROW(expr)` | `MANDATE_NOTHROW(expr)` |
| Specific type | `CHECK_THROWS_AS(expr, T)` | `REQUIRE_THROWS_AS(expr, T)` | `MANDATE_THROWS_AS(expr, T)` |
| Unconditional fail | `FAIL(msg)` / `FAULT(msg)` | — | — |
| Compile-time | `STATIC_REQUIRE(expr)` | — | — |
| Nested sub-test | `SUBSECTION("name"){...}` / `SUBTEST("name"){...}` | — | — |
| Explicit success | `SUCCESS()` | — | — |

## Test organization conventions

- **Directory convention**: test cases go in the `tests/` directory (source files use `.cc`).
- **CMake registration**: `find_package(Drogon CONFIG REQUIRED)` already `include`s `ParseAndAddDrogonTests.cmake` (`DrogonConfig.cmake.in:57-62`); afterwards just call `ParseAndAddDrogonTests(${test_target})` — **no need to hand-write `add_test`**. ⚠️ But it **does not scan directories**: the entry function only reads `get_target_property(SourceFiles ${TestTarget} SOURCES)` (`cmake/ParseAndAddDrogonTests.cmake:74-79`) and then resolves each entry by joining `${CMAKE_CURRENT_SOURCE_DIR}/${SourceFile}` (`:39-40`). In other words, **any `.cc` not listed in the `add_executable(...)` source list gets zero ctest entries registered, with no error reported** — the easiest trap to hit is "the test files are written in the tests directory, but `ctest` shows 0 tests". You also need `enable_testing()`, or `ctest` has no tests to run.
- **Registration granularity**: the parser grabs case names with the regex `[ \t]*DROGON_TEST[ \t]*\([a-zA-Z0-9_]+\)` (`:50`) and generates `add_test(NAME <case name> COMMAND <target> -r <case name>)` per name (`:68`) — same binary, one ctest entry per case. So: case names may contain only letters/digits/underscores and **must be unique across the whole target** (duplicates overwrite each other in ctest), and a `DROGON_TEST` written inside a comment is stripped by `RemoveComments`.
- **Automatic registration**: each `DROGON_TEST(MyTest)` macro generates a `DrObject` subclass; the framework registers it via `DrClassMap` during static initialization and enumerates and runs them when `drogon::test::run()` is called.
- **Batch test selection & clean return (drogon >= v1.9.14, `lib/src/drogon_test.cc:66, 151-178`)**: `-r <test1> <test2> ...` accepts multiple space-separated test names and runs them in the exact order given (validating all names up front and returning `1` on unknown or duplicate names). `drogon::test::run()` now returns normally instead of calling `exit()`, and `DROGON_TEST_NOINLINE` improves assertion-heavy compile times.

## Code generation

### unit type

```cpp
#include <drogon/drogon_test.h>

DROGON_TEST(${test_name}) {
    // Arrange
    auto resp = drogon::HttpResponse::newHttpResponse();

    // Act
    resp->setStatusCode(drogon::k200OK);
    resp->setBody("{\"status\":\"ok\"}");

    // Assert
    CHECK(resp->getStatusCode() == drogon::k200OK);
    CHECK(resp->body() == "{\"status\":\"ok\"}");
}
```

### integration type

```cpp
#include <drogon/drogon_test.h>

DROGON_TEST(${test_name}) {
    auto loop = drogon::app().getLoop();
    loop->queueInLoop([]() {
        auto client = drogon::HttpClient::newHttpClient("http://127.0.0.1:8080");
        auto req = drogon::HttpRequest::newHttpRequest();
        req->setPath("/api/endpoint");

        client->sendRequest(req, [](drogon::ReqResult result,
                                     const drogon::HttpResponsePtr &resp) {
            REQUIRE(result == drogon::ReqResult::Ok);
            CHECK(resp->getStatusCode() == drogon::k200OK);
        });
    });
}
```

### async_db type

```cpp
#include <drogon/drogon_test.h>

DROGON_TEST(${test_name}) {
    auto loop = drogon::app().getLoop();
    loop->queueInLoop([]() {
        auto client = drogon::app().getDbClient();
        client->execSqlAsync(
            "SELECT 1 AS result",
            [](const drogon::orm::Result &r) {
                CHECK(r.size() == 1);
                CHECK(r[0]["result"].as<int>() == 1);
            },
            [](const drogon::orm::DrogonDbException &e) {
                FAIL("DB query failed: " + std::string(e.base().what()));
            });
    });
}
```

### Test main()

```cpp
int main(int argc, char *argv[]) {
    drogon::app().setLogLevel(trantor::Logger::kDebug);

    // For DB tests, configure before run():
    // drogon::app().addDbClient(
    //     drogon::orm::Sqlite3Config{.filename = ":memory:"});

    return drogon::test::run(argc, argv);
}
```

## Hand-written test main pattern (pay-plugin practice, source-verified)

### The truth about DROGON_TEST_MAIN

`lib/inc/drogon/drogon_test.h` (767 lines in v1.9.14) contains **no** `DROGON_TEST_MAIN` macro — defining it does not expand into any main. The `#define DROGON_TEST_MAIN` at the top of pay-plugin and of the official drogon example (`examples/redis_cache/test/test_main.cc:1`) is a leftover that nothing consumes. Conclusions:
- the test main **must be hand-written**;
- when generating code, **do not** rely on (and do not generate) `#define DROGON_TEST_MAIN` for any behavior — it is purely historical decoration.

The real signature of `test::run` (`drogon_test.h:446`):

```cpp
namespace drogon { namespace test {
DROGON_EXPORT int run(int argc, char **argv);   // the return value is used directly as the process exit code
} }
```

### Hand-written main skeleton (integration tests running the full app)

When you need to load configuration / start real listeners, use the official drogon pattern (`examples/redis_cache/test/test_main.cc`; pay-plugin is structurally identical): put `app().run()` on a worker thread, have the main thread wait until the event loop is ready, run the tests, and finally exit gracefully:

```cpp
#include <drogon/drogon_test.h>
#include <drogon/drogon.h>
#include <future>
#include <thread>

int main(int argc, char **argv)
{
    // ---- Pre-setup area: complete before test::run ----
    // (1) Load configuration (including environment variable placeholder substitution)
    // (2) Rewrite the listening port to avoid clashing with the dev server (see the PAY_TEST_PORT pattern below)
    // drogon::app().loadConfigJson(std::move(processedConfig));

    std::promise<void> p1;
    std::future<void> f1 = p1.get_future();

    // Start the main loop on another thread
    std::thread thr([&]() {
        app().getLoop()->queueInLoop([&p1]() { p1.set_value(); });  // loop-ready signal
        app().run();
    });

    f1.get();                                // continue only after the event loop has truly started
    int status = test::run(argc, argv);      // main thread runs all DROGON_TEST

    app().getLoop()->queueInLoop([]() { app().quit(); });  // graceful exit
    thr.join();
    return status;
}
```

### The PAY_TEST_PORT port isolation pattern (field-tested in pay-plugin)

config.json is often a verbatim copy of the host example (port 5566); when the test binary shares a port with the local dev server, drogon's `reuse_port` makes the two processes **randomly hijack each other's requests**. After loading the configuration, the test main **must** rewrite the port:

```cpp
inline int testPort()
{
    if (const char *env = std::getenv("PAY_TEST_PORT"))
    {
        const int port = std::atoi(env);
        if (port > 0 && port < 65536)
            return port;
    }
    return 5567;   // default test port, avoiding the dev server's 5566
}

// before loadConfigJson, rewrite every listener in a loop:
for (auto &listener : processedConfig["listeners"])
{
    listener["port"] = testPort();
}
```

**Related discipline**: any URL inside `custom_config` that points to "this process itself" (e.g. `metrics_base_url`) must likewise be rewritten to the test port — otherwise the tests silently read the dev server's data (a pitfall recorded by pay-plugin).

### Preventing ctest hangs: get() a future only after it is ready

A failed drogon `CHECK` **does not abort** the test — after `CHECK(fut.wait_for(5s) == ready)` fails, the immediately following `fut.get()` blocks forever without a timeout and hangs the whole ctest run. Use a guard function to turn "waiting" into a fail-able assertion (field-tested in pay-plugin):

```cpp
template <typename T, typename Rep, typename Period>
inline bool waitForFutureReady(
    std::future<T> &fut,
    const std::chrono::duration<Rep, Period> &timeout)
{
    return fut.wait_for(timeout) == std::future_status::ready;
}

// usage: REQUIRE readiness first, then get
REQUIRE(waitForFutureReady(fut, std::chrono::seconds(5)));
auto value = fut.get();   // reached only when known ready
```

## CMake wiring (the pay-plugin `tests/CMakeLists.txt` pattern)

```cmake
cmake_minimum_required(VERSION 3.21)
project(MyAppTests CXX)
set(CMAKE_CXX_STANDARD 17)

add_executable(${PROJECT_NAME}
    main.cc
    unit/FooTest.cc
    integration/BarTest.cc
)
# tests reuse host code: link the host OBJECT/STATIC library targets
# (pay-plugin links pay_core pay_host_core)
target_link_libraries(${PROJECT_NAME} PRIVATE my_core my_host_core Drogon::Drogon)

# config.json / .env must sit next to the test binary (resolved against the runtime CWD)
add_custom_command(
    TARGET ${PROJECT_NAME} POST_BUILD
    COMMAND ${CMAKE_COMMAND} -E copy_if_different
            "${CMAKE_CURRENT_SOURCE_DIR}/../app/config.json"
            "$<TARGET_FILE_DIR:${PROJECT_NAME}>/config.json"
)
# .env is not committed: copy only when present (a clean CI checkout has no .env; the build must not fail)
if(EXISTS "${CMAKE_CURRENT_SOURCE_DIR}/../app/.env")
    add_custom_command(
        TARGET ${PROJECT_NAME} POST_BUILD
        COMMAND ${CMAKE_COMMAND} -E copy_if_different
                "${CMAKE_CURRENT_SOURCE_DIR}/../app/.env"
                "$<TARGET_FILE_DIR:${PROJECT_NAME}>/.env"
    )
endif()

if(MSVC)
    target_compile_options(${PROJECT_NAME} PRIVATE
        /bigobj   # heavy template instantiation (drogon handlers/test macros) exceeds the MSVC section limit
        /utf-8)   # same source-encoding contract as the library targets
endif()

# run all DROGON_TEST in a single process; the exit code is passed to CTest unchanged.
# WORKING_DIRECTORY is pinned to the binary directory so ./config.json and ./.env resolve.
# ⚠️ enable_testing() must appear before add_test in this CMakeLists (or a parent),
#    otherwise ctest reports "No tests were found" and add_test silently does nothing.
enable_testing()
add_test(NAME MyAppTests COMMAND ${PROJECT_NAME}
         WORKING_DIRECTORY $<TARGET_FILE_DIR:${PROJECT_NAME}>)
```

Pick one of this or the `ParseAndAddDrogonTests` approach from the "CMake registration" section:
- `ParseAndAddDrogonTests(target)`: one ctest entry per `DROGON_TEST` (`-r Name` runs a single case); failure localization is fine-grained, but each entry starts a full process (re-loading config / re-creating connections). It likewise requires `enable_testing()`, and **it only reads the target's SOURCES** (see above).
- Single `add_test` running everything (the pay-plugin pattern): one process runs all cases sequentially, paying the startup overhead once; isolation needs are solved with ports/DB names (see next section).

## Parallel/serial notes (port and database isolation)

- **Port conflicts**:
  - The test listening port **must** differ from the dev server and from other test binaries running at the same time (overridable via the PAY_TEST_PORT environment variable, defaulting to a dedicated port); with `reuse_port` enabled, same-port processes hijack each other's requests — the symptom is "random failures" rather than "startup failure", which is extremely hard to diagnose.
  - Inside integration tests, the port in `HttpClient::newHttpClient("http://127.0.0.1:<port>")` must use the same test port constant; **never** hard-code the dev port into a test case.
- **Database isolation**:
  - Tests **must** connect to a dedicated database (separate `dbname`, or sqlite `:memory:`); **never** point at dev/prod databases — test data would pollute real data. In multi-environment configuration, declare the test database separately in `config.ci.json` (authforge practice: the CI configuration uses in-memory storage / disables persistence).
  - When state cleanup is needed, prefer **transaction rollback** (open a transaction per case, rollback after the assertions), with TRUNCATE reset scripts as the second choice; reset scripts must **never** enter the production migration version chain (pay-plugin keeps the `sql/000_*.sql` test reset helpers outside the version chain, and the deployer skips them automatically).
  - Under ctest parallelism (`ctest -j`), cases sharing a database trample each other: either isolate the database per worker (sequence numbers in the DB name) or declare the suite serial (ctest resource/label constraints).
- **Config coupling**: when changing the listening port, also check the self-URLs inside `custom_config` (see the PAY_TEST_PORT section).

## Key rules

1. **Async tests use `queueInLoop` + assertions in callbacks**, not `done()` or `async/await`
2. **`CHECK` vs `REQUIRE`**: use `CHECK` for non-fatal (continues), `REQUIRE` for fatal (stops test)
3. **Database tests assert inside callbacks** (`execSqlAsync` success/failure callbacks)
4. **`addDbClient` is called in `main()`**, not inside test cases
5. Hand-write the test main (drogon has no `DROGON_TEST_MAIN` macro); integration tests use the "worker thread `app().run()` + `test::run` + `queueInLoop(quit)`" skeleton.
6. Isolate the test port from the dev server (the PAY_TEST_PORT pattern); rewrite the self-URLs in `custom_config` as well.
7. Wait on futures with `REQUIRE(waitForFutureReady(...))` before `.get()`; bare `get()` is **forbidden** (root cause of ctest hangs).
8. Tests connect to a dedicated DB / use transaction rollback; CMake POST_BUILD copies config.json/.env (.env copied conditionally); add `/bigobj /utf-8` for MSVC.

## Error handling

- `test_name` is empty: return error message
- `test_type` is invalid: return error message listing valid types
- Generation fails: return error message
