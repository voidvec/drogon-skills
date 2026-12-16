---
name: drogon-gen-test
description: Use when you need to write DROGON_TEST tests for drogon projects (async callback assertions, database tests, custom main, and port isolation).
license: MIT
---

# drogon-gen-test

Generate drogon DROGON_TEST test cases.

## Use cases

When you need to write test cases for a drogon application, use this skill to quickly generate test code that follows the drogon testing framework conventions.

## Input parameters

- `test_name`: Test name
- `test_type`: Test type (`unit`, `integration`, `async_db`)
- `assertions`: Assertion description (e.g. `status=200, body contains "success"`)

## Output

1. A `DROGON_TEST(TestName)` test case
2. Appropriate assertions (`CHECK` vs `REQUIRE` vs `MANDATE`)
3. Async test patterns (if needed)
4. Test data setup and cleanup code

## Examples

```
/drogon-gen-test test_name=UserLogin test_type=integration assertions="status=200, body contains token"
```

Generates a user login integration test.

## Reference files
See `references/code-guide.md` for the detailed implementation guide (covering parameter validation, code templates, and the Forbidden Patterns). Read it before generating code.
