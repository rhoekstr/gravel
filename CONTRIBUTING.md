# Contributing to Gravel

Thanks for your interest in contributing! This document describes the process for submitting changes.

## Ways to Contribute

- **Bug reports** — Open an issue with a minimal reproducer
- **Feature requests** — Open an issue describing the use case and proposed API
- **Documentation** — Fix typos, improve explanations, add examples
- **Code** — Bug fixes, new features, performance improvements

## What Gravel Is For

Gravel measures how vulnerable a network is when parts of it fail: how isolated a place becomes, which roads matter most, and who
loses access to a service. It serves hazards research and planning.

- **It fits** if it helps answer one of those questions, for roads or for other infrastructure networks, and can be tested.
- **It probably doesn't fit** if it is a general routing engine, live traffic, or turn-by-turn navigation. Traffic assignment is a
  separate, experimental layer in `gravel.flow`; the core works on the shape of the network, not on demand.

Open an issue before starting something large, so we can agree on where it belongs. The reasoning behind past decisions is in
[`docs/PRD.md`](https://github.com/rhoekstr/gravel/blob/main/docs/PRD.md).

**The public API is a promise to users.** People install Gravel from PyPI and build on it, so a change to a public function,
type or default needs a reason, tests, and an entry in the changelog.

## Development Setup

### Prerequisites

- C++20 compiler (GCC 11+, Clang 14+, MSVC 2022+)
- CMake 3.24+
- Python 3.10+ (for bindings)
- libosmium (optional, for OSM support): `brew install libosmium` / `apt install libosmium2-dev`

### Build from source

```bash
git clone https://github.com/rhoekstr/gravel.git
cd gravel

# Debug build with tests
cmake -B build -DCMAKE_BUILD_TYPE=Debug -DGRAVEL_BUILD_TESTS=ON -DGRAVEL_BUILD_PYTHON=ON
cmake --build build -j

# Run tests
ctest --test-dir build --output-on-failure
```

### Optional parts

OpenMP and libosmium are used if they are found, and left out otherwise. Arrow is off unless you ask for it. Check for a part
before relying on it:

| Part | Adds | Build option | Python | C++ |
|---|---|---|---|---|
| OpenMP | Parallel analysis | found automatically | `gravel.HAS_OPENMP` | `GRAVEL_HAS_OPENMP` |
| libosmium | OpenStreetMap files | `-DGRAVEL_USE_OSMIUM=ON` | `gravel.HAS_OSM` | `GRAVEL_HAS_OSMIUM` |
| Apache Arrow | Parquet output | `-DGRAVEL_USE_ARROW=ON` | `gravel.HAS_ARROW` | `GRAVEL_HAS_ARROW` |

**On a Mac, install OpenMP first** with `brew install libomp`. Without it, everything works but runs on one core.

### Docs site

The API pages are generated from the compiled package, so install it first:

```bash
pip install . -r docs/requirements.txt
make -C docs html SPHINXOPTS="-W --keep-going"   # fails on warnings, as CI does
```

## Code Style

### C++

- **C++20** — use modern features (concepts, ranges, `std::span`)
- **Header guards** via `#pragma once`
- **Namespace** `gravel::` for all public symbols; `gravel::internal::` for implementation details
- **Structure-of-arrays** for hot data paths
- **Doxygen-style** comments on every public function
- **No raw `new`/`delete`** — use `std::unique_ptr` / `std::make_unique`
- **`const` by default** — mark non-const only when mutation is needed
- **Include order**: own header first, then project headers, then system

### Python

- **PEP 8** style (enforced by `ruff`)
- **Type hints** for public functions
- **Docstrings** for every exported function/class

### Commit Messages

Follow the [Conventional Commits](https://www.conventionalcommits.org/) format:

```
feat(location_fragility): add directional asymmetry metric
fix(ch_query): correct handling of self-loops
docs(readme): update installation instructions
perf(bridges): reduce find_bridges memory by 40%
refactor(simplify): extract degree2 into separate file
test(scenario): add regression test for flood polygon
```

## Testing

### C++ tests (Catch2)

All new features require unit tests in `tests/test_*.cpp`:

```cpp
TEST_CASE("my_feature handles edge case X", "[my_feature]") {
    // arrange
    auto graph = make_test_graph();

    // act
    auto result = my_feature(graph);

    // assert
    REQUIRE(result.some_field == expected_value);
}
```

### Python tests (pytest)

```bash
cd python
pytest tests/
```

### Regression tests

Real-world OSM data tests live in `tests/test_real_osm.cpp` and `tests/test_performance_profile.cpp`. They require `GRAVEL_USE_OSMIUM=ON`. Don't break these without a good reason.

## Pull Request Process

1. Fork the repo and create a feature branch
2. Make your changes following the code style above
3. Add/update tests
4. Ensure `ctest --test-dir build` passes with no failures
5. Update `CHANGELOG.md` under an "Unreleased" section
6. Update `REFERENCE.md` and `docs/api/python.md` if you added/changed public API
7. Submit a PR with a clear description of the change and its motivation

### Which document to update

| When you change | Update |
|---|---|
| Anything users can see | `CHANGELOG.md`, under "Unreleased" |
| A public function, type or default | `REFERENCE.md`, and `docs/api/python.md` for Python names |
| Installation, or the first steps | `README.md`, `docs/installation.md`, `docs/quickstart.md` |
| Access to services | `docs/ACCESS_GUIDE.md` |
| The architecture, or a settled decision | `docs/PRD.md` |
| Development setup or style | This file |

Comments and documents describe how things work now. What changed goes in the changelog.

## Where Code Lives

Public headers are in `include/gravel/<module>/` and their code is in `src/<module>/`.

| Path | What |
|---|---|
| `core/` | The graph, basic routing, edge geometry |
| `ch/` | Contraction hierarchies and queries on them |
| `simplify/` | Graph simplification and bridges |
| `fragility/` | Route, location, county and scenario fragility |
| `geo/` | Regions, snapping and point-in-polygon |
| `datasets/` | Loaders for OpenStreetMap, TIGER and infrastructure networks |
| `us/` | US Census specializations |
| `analysis/`, `io/`, `snap/`, `validation/` | Shared analysis, file formats, snapping to roads and input checks |
| `python/bindings.cpp` | The Python bindings |
| `python/gravel/` | Python code: `services/` (access to services), `flow.py`, `viz.py`, `datasets/`, `interop.py` |
| `cli/`, `bench/`, `scripts/`, `examples/` | Command-line tools, benchmarks, national runs and examples |
| `tests/`, `python/tests/` | C++ and Python tests |

`gravel.services` is Python built on the public API, and nothing else in Gravel depends on it.

## Architecture Rules

Respect the sub-library dependency DAG (see `docs/PRD.md` section "Architecture Overview"). Any include that crosses a boundary in the wrong direction is a build error. Put new code in the lowest layer that works.

| Library | May depend on | Must NOT depend on |
|---------|---------------|---------------------|
| `gravel-core` | stdlib, OpenMP | Everything else |
| `gravel-ch` | core | simplify, fragility, geo, us |
| `gravel-simplify` | core, ch | fragility, geo, us |
| `gravel-fragility` | core, ch, simplify | geo, us |
| `gravel-geo` | core, simplify | fragility, us |
| `gravel-datasets` | core, simplify, geo | fragility, us |
| `gravel-us` | geo, datasets | fragility |

## Reporting Security Issues

Do not open a public issue for security vulnerabilities. See [SECURITY.md](https://github.com/rhoekstr/gravel/blob/main/SECURITY.md).

## License

By contributing, you agree that your contributions will be licensed under the Apache License 2.0 (see `LICENSE`).
