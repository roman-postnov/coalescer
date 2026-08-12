# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[semantic versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.3.0] — 2026-08-12

### Added

- `coalescer.sync.Coalescer` and `coalescer.sync.coalesce` deduplicate synchronous calls across
  threads while sharing the async API's key builders and key semantics.

### Changed

- `@coalesce(group=...)` now rejects a `Coalescer` from the other API at decoration time.

## [0.2.0] — 2026-08-11

### Added

- `@coalesce` accepts any callable whose `__call__` is a coroutine function, not only functions
  defined with `async def`.

### Changed

- An unhashable argument that is not a list, dict, set or tuple now raises `TypeError` instead of
  being keyed by a `repr()` of the call.
- `@coalesce(noself=True)` raises `TypeError` where there is no `self` to leave out.

### Fixed

- The default key carries the function itself, not its module and qualified name, which closures
  from one factory share.
- Unhashable arguments are keyed by a snapshot of what they hold, not by a `repr()` that may hide
  the state telling them apart.
- `do()` raises `RuntimeError` instead of hanging when the work for a key calls `do()` for that
  same key, which used to leave the key hanging for every later caller too.
- `forget()` in another thread could make a settling flight's done callback raise `KeyError`.

## [0.1.0] — 2026-08-09

First release: asyncio only, no dependencies.

### Added

- `Coalescer` — a keyed group that collapses concurrent calls into one execution,
  with `do()`, `forget()` and `len()`.
- `@coalesce` — decorator form, usable bare or with options (`key`, `key_builder`,
  `noself`, `group`, `timeout`).
- `timeout` — a per-caller deadline, raising `asyncio.TimeoutError`. It bounds the
  caller that set it and leaves the shared work running for everyone else still
  waiting; `Coalescer.do()` takes none, since its keyword arguments belong to the
  wrapped function.
- `default_key_builder` and `build_key`, using the
  `key_builder(func, *args, **kwargs)` calling convention that cache decorators
  use, so one callable can serve both.
- Per-caller cancellation: the work runs in a task owned by the group, so one
  caller timing out never disturbs the others, and the work is cancelled once the
  last waiter leaves.
- Per-event-loop registries, so a module-level group survives more than one
  `asyncio.run()`.
- `py.typed` — the package ships its own annotations.

[Unreleased]: https://github.com/roman-postnov/coalescer/compare/v0.3.0...HEAD
[0.3.0]: https://github.com/roman-postnov/coalescer/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/roman-postnov/coalescer/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/roman-postnov/coalescer/releases/tag/v0.1.0
