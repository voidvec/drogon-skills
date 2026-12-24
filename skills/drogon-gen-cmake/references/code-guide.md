# drogon-gen-cmake Implementation

## Input parsing

Extract from user input:
- `project_name`: project name (required)
- `enable_orm`: whether to enable ORM (default `false`)
- `enable_redis`: whether to enable Redis (default `false`)
- `enable_websocket`: whether to enable WebSocket (default `false`)
- `cxx_standard`: C++ standard (default `20`)
- `use_coroutine`: whether to enable coroutines (default `false`)

## CMakeLists.txt template

```cmake
cmake_minimum_required(VERSION 3.15)
project(${project_name} CXX)

set(CMAKE_CXX_STANDARD ${cxx_standard})
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)

# The package name and target name must both be copied with exact casing: what gets exported is Drogon::Drogon
find_package(Drogon CONFIG REQUIRED)

add_executable(${project_name} src/main.cc)
target_link_libraries(${project_name} PRIVATE Drogon::Drogon)

if(${enable_orm})
    # ORM has no standalone target: the orm_lib source files are compiled straight into the drogon main library
    # (drogon CMakeLists.txt:399/429/456 accumulate the pg/mysql/sqlite3 impls into DROGON_SOURCES,
    #   a variable finally wired into the main target by :767 target_sources(... PRIVATE ...)),
    # so linking Drogon::Drogon already brings it in. The real prerequisite is drogon's own build switches:
    #   -DBUILD_ORM=ON(CMakeLists.txt:9), plus per-backend -DUSE_POSTGRESQL / -DUSE_MYSQL / -DUSE_SQLITE3
    #   (CMakeLists.txt:655-671 are only option switches; the real find_package probes come earlier,
    #    pg :367 / mysql :406-407 / sqlite3 :442-443)
    # If the upstream package was built with ORM off or the client libraries were not found, no amount of
    # target_link_libraries added here can save it — probe at configure time instead of generating a link target that does not exist.
    message(STATUS "ORM enabled: provided by Drogon::Drogon, verify the Drogon build enabled it")
endif()

if(${enable_redis})
    # Same as above: the Redis client (nosql_lib/redis/src/*.cc, CMakeLists.txt:499-506) is also compiled into the main library,
    # with no standalone exported target. The switch is BUILD_REDIS (:23, a CMAKE_DEPENDENT_OPTION depending on BUILD_ORM),
    # and it additionally requires find_package(Hiredis) to succeed (:468).
    # ⚠️ When Hiredis is not found, drogon does not error and builds as usual — it just switches to stubs like
    #    lib/src/RedisClientSkipped.cc — and a runtime call to newRedisClient will
    #    LOG_FATAL "Redis is not supported by drogon, please install the hiredis library first."
    #    then **abort()**, killing the process outright (not an exception; it cannot be caught).
    #    So the Redis dependency must be verified at configure time; do not wait for runtime.
    message(STATUS "Redis enabled: provided by Drogon::Drogon")
endif()

if(${enable_websocket})
    # WebSocket is likewise in the main library; no extra linking is needed.
endif()

if(${use_coroutine})
    # ⚠️ Coroutines are not decided by the consumer: USE_COROUTINE is drogon's **own** CMake option
    # (CMakeLists.txt:544-548: it defaults ON only under `if (DROGON_CXX_STANDARD EQUAL 20)`, otherwise OFF).
    # Note the criterion is drogon's self-computed DROGON_CXX_STANDARD (:108-113: an explicitly set CMAKE_CXX_STANDARD
    # is honored, otherwise HAS_ANY/HAS_STRING_VIEW/HAS_COROUTINE probing decides 17 or 20).
    # Writing target_compile_definitions(... PRIVATE USE_COROUTINE) downstream has no effect at all on the installed
    # Drogon::Drogon. What the consumer side must do is keep the C++ standard >= 20,
    # and make sure drogon itself was built with this switch on.
    if(CMAKE_CXX_STANDARD LESS 20)
        message(FATAL_ERROR "use_coroutine requires C++20 (got ${CMAKE_CXX_STANDARD})")
    endif()
endif()
```

## File generation

1. Substitute the template's `${project_name}`, `${cxx_standard}`, `${enable_orm}` etc. variables with actual values
2. Generate the `CMakeLists.txt` file into the project root

## Forbidden Patterns

- **Dependency discovery**: use `find_package(Drogon CONFIG REQUIRED)` + `target_link_libraries(... Drogon::Drogon)`. **Never** hand-write `include_directories()` (header paths propagate automatically via INTERFACE_INCLUDE_DIRECTORIES), and **never** link `libdrogon.a` (hardcoded paths are not portable).
- **ORM integration**: linking `Drogon::Drogon` is enough — ORM and Redis are both compiled into the main library; there are **no** targets like `drogon::orm_lib` / `libdrogon_orm.a` / `drogon::redis_client` to link (writing something like `drogon::orm_lib` makes CMake fail right away with "target not found"). <!-- fact-guard-waived:drogon::orm_lib --> <!-- fact-guard-waived:drogon::redis_client -->Whether ORM is available depends on **drogon's own** build switches (`BUILD_ORM` + `USE_POSTGRESQL`/`USE_MYSQL`/`USE_SQLITE3`); probing with something like `check_include_file_cxx(drogon/orm/DbClient.h ...)` is more honest than blindly adding link lines.
- **Conan install**: when installing via Conan, pass `-DBUILD_ORM`, `-DUSE_SQLITE3` etc. according to the Conan recipe's options; check the same options when building manually. **Never** hardcode drogon install paths (e.g. `/usr/local/include/drogon`), **never** assume a particular installation method.
- **Plugin/filter compilation**: user-written `HttpPlugin` / `HttpFilter` code needs to link `Drogon::Drogon`, with headers included as `#include <drogon/HttpController.h>`. **Never** omit this dependency, **never** misuse `target_include_directories()` (headers already propagate via `Drogon::Drogon`).
- **Target name casing (verified against v1.9.14 source)**: the target in drogon's export set is **`Drogon::Drogon`**, and it is the only target exported by DrogonTargets (`add_library(Drogon::Drogon ALIAS ...)`; `cmake/templates/DrogonConfig.cmake.in:7-8` states verbatim "This module defines the following IMPORTED target: Drogon::Drogon"). Scope caveat: **"only" refers to drogon's own export set**, not to "the consumer seeing a single imported target" — `find_dependency(Trantor/Jsoncpp/UUID/ZLIB ...)` in `DrogonConfig.cmake.in:14-20` brings dependent targets such as `Trantor::Trantor` in as well. ORM/Redis indeed have no standalone target to link. The official template generated by `drogon_ctl create project` likewise uses `Drogon::Drogon` (drogon source `drogon_ctl/templates/cmake.csp:39-40`). `drogon::drogon` is a legacy spelling, **never generate it**; CMake target names are case-sensitive, and the two must not be mixed.
- **v1.9.14 build options (`CMakeLists.txt:12, 20-25, 200-211`)**: `DROGON_USE_BOOST_UUID=ON` replaces OS `libuuid` with Boost.UUID; `USE_STATIC_LIBS_ONLY=ON` links `jsoncpp_static` when `jsoncpp` is found via CONFIG mode; `DEFAULT_SOURCE_EXTENSION` / `DEFAULT_HEADER_EXTENSION` set `drogon_ctl`'s default file extensions (default `cc`/`h`).

## drogon_create_views (CSP view compilation integration, verified against source)

drogon installs `cmake/DrogonUtilities.cmake` with the package (drogon source `CMakeLists.txt:844-846` installs it into `INSTALL_DROGON_CMAKE_DIR`). `DrogonConfig.cmake.in:57-62` includes DrogonTargets / DrogonUtilities / ParseAndAddDrogonTests in sequence inside the `if(NOT TARGET Drogon::Drogon)` branch — which means **when `Drogon::Drogon` is already defined elsewhere (e.g. drogon sources pulled in directly via `add_subdirectory` or FetchContent), these two helper functions are not included automatically**; you need to `include(DrogonUtilities)` yourself (together with `list(APPEND CMAKE_MODULE_PATH ...)`). With the normal `find_package(Drogon CONFIG REQUIRED)` path you can use the sole exported function directly.

The real signature uses **positional parameters** (`DrogonUtilities.cmake:2-4` header comment; implementation `:5-72`):

```cmake
drogon_create_views(<target> <source_path> <output_path>
                    [TRUE use_path_as_namespace] [<prefixed namespace>])
```

- Argument 1: the target (the `.cc` generated for the views is merged in via `target_sources(target PRIVATE ...)`, `DrogonUtilities.cmake:80`)
- Argument 2: the directory containing the `.csp` files (internally `file(GLOB_RECURSE ... *.csp)`, `:11`)
- Argument 3: the output directory (`.h/.cc` are generated here, after a `file(MAKE_DIRECTORY)`, `:10`)
- Argument 4: passing the literal `TRUE` enables `--path-to-namespace` (path converted to namespace, `:31-33`)
- Argument 5: namespace prefix (`::` is replaced with `_` and spliced into the class name, `:34-40`)

```cmake
find_package(Drogon CONFIG REQUIRED)   # DrogonUtilities.cmake is already included

add_executable(web src/main.cc)
drogon_create_views(web ${CMAKE_CURRENT_SOURCE_DIR}/views
                        ${CMAKE_CURRENT_BINARY_DIR}/generated_views TRUE)
```

Note: this function has **no** keyword arguments such as `SOURCE_DIR`/`PATH` (a common mis-write); with fewer than 3 arguments it silently returns (`:6-9`).

## DROGON_TEST integration (verified against source)

- **The `DROGON_TEST_MAIN` macro does not exist**: `lib/inc/drogon/drogon_test.h` (767 lines) contains no definition of that macro; the test main **must be hand-written**. In drogon's official example (`examples/redis_cache/test/test_main.cc:1`), the `#define DROGON_TEST_MAIN` at the top of the file is a leftover that no header consumes; copying it is harmless but does **not** auto-generate a main. The main skeleton is in the `drogon-gen-test` skill (`test::run(argc, argv)` declared at `drogon_test.h:446`).
- **`drogon_discover_tests` does not exist**: drogon's cmake directory (`cmake/DrogonUtilities.cmake`, `cmake/Packages.cmake`) exports only one function, `drogon_create_views`. Bulk test registration uses `ParseAndAddDrogonTests(<target>)` from `ParseAndAddDrogonTests.cmake:74` (installed with drogon too, drogon `CMakeLists.txt:845-846`); it scans the target's SOURCES for `DROGON_TEST(Name)` and adds each one via `add_test(NAME Name COMMAND target -r Name)` (`ParseAndAddDrogonTests.cmake:68`).

```cmake
enable_testing()
add_executable(my_tests tests/main.cc tests/user_test.cc)
target_link_libraries(my_tests PRIVATE Drogon::Drogon)

include(ParseAndAddDrogonTests)        # or point to this file inside the drogon install directory
ParseAndAddDrogonTests(my_tests)
```

## CMake integration of drogon_ctl-generated models (OBJECT library isolation)

The `.h/.cc` generated by `drogon_ctl create model` **must not be hand-edited**, so both pay-plugin/authforge isolate them into a separate OBJECT library: outside the first-class target's WERROR tripwire, and able to carry their own MSVC compatibility options (pattern verified in pay-plugin):

```cmake
# OBJECT library dedicated to generated code: drogon_ctl output, never hand-edited, no -Werror attached
add_library(xxx_models OBJECT
    src/models/Order.cc
    src/models/User.cc
)
target_include_directories(xxx_models PRIVATE src/models)
target_link_libraries(xxx_models PRIVATE Drogon::Drogon)

if(MSVC)
    target_compile_options(xxx_models PRIVATE /FI"orm_compat.h" /utf-8)
    target_compile_definitions(xxx_models PRIVATE
        _SILENCE_CXX17_CODECVT_HEADER_DEPRECATION_WARNING)
else()
    target_compile_options(xxx_models PRIVATE -include orm_compat.h)
endif()

# The main target pulls in the object files via $<TARGET_OBJECTS> — no target_link_libraries,
# so the private helper target does not have to enter install(EXPORT) (pay-plugin pattern)
target_sources(${project_name} PRIVATE $<TARGET_OBJECTS:xxx_models>)
```

## Conan 2 + find_package full chain (pay-plugin pattern)

conanfile.py (excerpted from the pay-plugin `conanfile.py`, updated to drogon/1.9.14):

```python
from conan import ConanFile
from conan.tools.cmake import CMake, CMakeDeps, CMakeToolchain, cmake_layout

class MyAppConan(ConanFile):
    settings = "os", "compiler", "build_type", "arch"

    def requirements(self):
        # transitive_headers/transitive_libs: targets that use drogon headers/symbols directly must see them
        self.requires("drogon/1.9.14", transitive_headers=True, transitive_libs=True)

    def layout(self):
        cmake_layout(self)
        # Pin the generators directory to a config-independent stable path so CMakePresets can reference it
        # (otherwise single-config generators put it under build/<build_type>/generators)
        self.folders.generators = "build/generators"

    def generate(self):
        CMakeToolchain(self).generate()
        CMakeDeps(self).generate()
```

CMakePresets.json works alongside it (per-preset binaryDir + pointing at the stable toolchain path + platform conditions):

```json
{
  "version": 3,
  "cmakeMinimumRequired": { "major": 3, "minor": 21, "patch": 0 },
  "configurePresets": [
    {
      "name": "linux-release",
      "generator": "Unix Makefiles",
      "binaryDir": "${sourceDir}/build/linux-release",
      "cacheVariables": {
        "CMAKE_BUILD_TYPE": "Release",
        "CMAKE_TOOLCHAIN_FILE": "${sourceDir}/build/linux-release/build/generators/conan_toolchain.cmake"
      },
      "condition": { "type": "equals", "lhs": "${hostSystemName}", "rhs": "Linux" }
    },
    {
      "name": "windows-msvc",
      "generator": "Visual Studio 17 2022",
      "architecture": { "value": "x64", "strategy": "set" },
      "binaryDir": "${sourceDir}/build/windows-msvc",
      "cacheVariables": {
        "CMAKE_TOOLCHAIN_FILE": "${sourceDir}/build/windows-msvc/build/generators/conan_toolchain.cmake"
      },
      "condition": { "type": "equals", "lhs": "${hostSystemName}", "rhs": "Windows" }
    }
  ],
  "buildPresets": [
    { "name": "linux-release", "configurePreset": "linux-release" },
    { "name": "windows-msvc", "configurePreset": "windows-msvc", "configuration": "Release" }
  ]
}
```

Command chain (preset names map one-to-one to output folders):

```bash
conan install . --output-folder=build/linux-release -s build_type=Release -s compiler.cppstd=17 --build=missing
cmake --preset linux-release
cmake --build --preset linux-release
```

On the CMakeLists side use `find_package(Drogon CONFIG REQUIRED)` (the lowercase package name `drogon` generated by Conan CMakeDeps also works; verified in pay-plugin). **Never** hand-write `CMAKE_PREFIX_PATH` pointing at legacy Conan (v1)'s `conanbuildinfo.cmake` in a Conan 2 workflow.

## MSVC specifics

- `/bigobj`: drogon templates + ORM generated code often exceed MSVC's per-target section limit; add it to both the host and the test targets (verified in pay-plugin).
- `/FI"orm_compat.h"` (MSVC) and `-include orm_compat.h` (GCC/Clang): force-include a compatibility shim header that backfills the codecvt/deprecation surface for the generated model code (verified in pay-plugin; the shim lives in the models directory as `src/models/orm_compat.h`).
- `/utf-8`: parse sources as UTF-8 (required for Chinese comments in sources without a BOM; same contract as the library target; verified in pay-plugin).
- `_SILENCE_CXX17_CODECVT_HEADER_DEPRECATION_WARNING`, `_CRT_SECURE_NO_WARNINGS`: silence deprecation warnings from generated code.

## Cross-platform compiler differences quick reference

| Item | GCC | Clang | MSVC |
|----|-----|-------|------|
| force-include | `-include file.h` | `-include file.h` | **`/FI"file.h"`** |
| large object files | not needed | not needed | **`/bigobj` required** |
| source encoding | UTF-8 by default | UTF-8 by default | **add `/utf-8` explicitly** |
| warning baseline | `-Wall -Wextra` | `-Wall -Wextra` | `/W4` |
| generators | single-config | single-config | VS multi-config (`CMAKE_BUILD_TYPE` has no effect; use the build preset's `configuration`) |

## Error handling

- `project_name` is empty: return an error message
- `cxx_standard` is not `17` or `20`: return an error message
- File write fails: return an error message
