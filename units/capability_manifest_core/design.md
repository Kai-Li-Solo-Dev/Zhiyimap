# Unit Design: `capability_manifest_core`

- **Unit**: `capability_manifest_core` (Layer A — Immutable Core Floor)
- **Decision Reference**: `d_v22_capability_unit` (confirmed by human, round 1)
- **Language**: Python 3.11+ (stdlib only, zero I/O, zero subprocess calls)
- **Dependencies**: None
- **Complexity Ceiling**: `CC <= 8` per function (hard cap `<= 10`)

## File Scope
- `zhiyimap/units/capability_manifest_core.py` (only product file in scope)

## Non-Goals
- Does NOT run `git` commands, invoke `subprocess`, or inspect `.git/` on disk.
- Does NOT perform any file I/O, environment variable reads, network calls, or logging.
- Does NOT discover extractors, execute extractors, or mutate caller-supplied collections.
- Does NOT assemble the broader `catalog` payload outside `catalog["capabilities"]`.
- Does NOT depend on third-party packages or other `zhiyimap` units.

## Constants
- `SCHEMA_VERSION: str = "1.0"`
- `_MANIFEST_KEYS: frozenset[str] = frozenset({"schema_version", "extractors", "git", "unchecked_layers"})`
- `_GIT_KEYS: frozenset[str] = frozenset({"available", "shallow", "commits_requested", "commits_observed"})`
- `_UNCHECKED_KEYS: frozenset[str] = frozenset({"layer", "reason"})`

## Canonical Automatic Disclosure Entries (SPEC-CMC-03)
When `build_capability_manifest` runs, it automatically inserts these `(layer, reason)` entries into `unchecked_layers` before deduplicating and sorting by `(layer, reason)`:
- `git_available is False` -> `{"layer": "git_history", "reason": "git_unavailable"}`
- `git_shallow is True` -> `{"layer": "git_history", "reason": "shallow_clone"}`
- `git_available is True and git_commits_observed < git_commits_requested` -> `{"layer": "git_history", "reason": "partial_git_history"}`

Note: Because the third rule requires `git_available is True`, a repo with `git_available=False` and `git_commits_observed=0 < git_commits_requested` emits `git_unavailable` only (not `partial_git_history`). A repo with `git_available=True`, `git_shallow=True`, and `git_commits_observed < git_commits_requested` emits both `partial_git_history` and `shallow_clone`.

## Function List Lock

### Public Functions

1. **`build_capability_manifest(*, git_available: bool, git_shallow: bool, git_commits_requested: int, git_commits_observed: int, enabled_extractors: tuple[str, ...] | list[str], skipped_checks: tuple[tuple[str, str], ...] | list[tuple[str, str]] = ()) -> dict[str, object]`**
   - **Limits**: `CC <= 8` (target `CC = 6`), zero I/O, stdlib only.
   - **Behavior**:
     - Validates `git_*` flags, counts, and contradictions via `_validate_git_state`.
     - Validates and normalizes `enabled_extractors` via `_normalize_extractors` into a sorted, unique list of trimmed non-empty strings.
     - Validates and normalizes `skipped_checks` via `_normalize_skipped_checks`, merges automatic git disclosure entries per SPEC-CMC-03, deduplicates, and sorts by `(layer, reason)`.
     - Returns canonical dict:
       ```python
       {
           "schema_version": "1.0",
           "extractors": [...],
           "git": {
               "available": bool,
               "shallow": bool,
               "commits_requested": int,
               "commits_observed": int,
           },
           "unchecked_layers": [{"layer": str, "reason": str}, ...],
       }
       ```
   - **Errors**: Raises `ValueError` fail-closed on any type error, bool-as-int, negative int, git contradiction (`git_available=False` with `git_shallow=True` or `git_commits_observed > 0`), non-sequence or string passed as collection, non-2-tuple `skipped_checks` entry, or empty/whitespace-only extractor, layer, or reason string.

2. **`validate_capability_manifest(manifest: object) -> None`**
   - **Limits**: `CC <= 8` (target `CC = 6`), zero I/O, stdlib only.
   - **Behavior**:
     - Requires `manifest` to be a `dict` with exact keys `_MANIFEST_KEYS` (no missing or extra keys).
     - Requires `manifest["schema_version"] == SCHEMA_VERSION` (exact `str`).
     - Validates `manifest["extractors"]` via `_validate_extractors`.
     - Requires `manifest["git"]` to be a `dict` with exact keys `_GIT_KEYS` and validates types and git contradiction invariants via `_validate_git_state`.
     - Validates `manifest["unchecked_layers"]` via `_validate_unchecked_layers`.
     - Returns `None` on success.
   - **Errors**: Raises `ValueError` fail-closed on any schema, key, type, canonicalization, or git contradiction violation.

### Private Helper Functions

3. **`_require_bool(value: object, name: str) -> bool`**
   - **Limits**: `CC <= 8` (target `CC = 2`), zero I/O, stdlib only.
   - **Behavior**: Returns `value` if `isinstance(value, bool)`; otherwise raises `ValueError(f"{name} must be a bool")`.

4. **`_require_non_negative_int(value: object, name: str) -> int`**
   - **Limits**: `CC <= 8` (target `CC = 3`), zero I/O, stdlib only.
   - **Behavior**: Returns `value` if `isinstance(value, int) and not isinstance(value, bool) and value >= 0`; otherwise raises `ValueError(f"{name} must be a non-negative int")`.

5. **`_require_trimmed_str(value: object, name: str) -> str`**
   - **Limits**: `CC <= 8` (target `CC = 4`), zero I/O, stdlib only.
   - **Behavior**: Returns `value` if `isinstance(value, str) and bool(value) and value == value.strip()`; otherwise raises `ValueError(f"{name} must be a non-empty trimmed str")`.

6. **`_validate_git_state(*, available: object, shallow: object, commits_requested: object, commits_observed: object) -> dict[str, object]`**
   - **Limits**: `CC <= 8` (target `CC = 4`), zero I/O, stdlib only.
   - **Behavior**: Validates booleans and non-negative ints, rejects `not available and shallow` and `not available and commits_observed > 0` with `ValueError`, and returns `{"available": ..., "shallow": ..., "commits_requested": ..., "commits_observed": ...}`.

7. **`_normalize_extractors(enabled_extractors: object) -> list[str]`**
   - **Limits**: `CC <= 8` (target `CC = 5`), zero I/O, stdlib only.
   - **Behavior**: Requires `isinstance(enabled_extractors, (tuple, list))`, validates every item is a `str` with non-empty `.strip()`, and returns `sorted(set(...))` of trimmed strings. Raises `ValueError` on invalid container or item.

8. **`_normalize_skipped_checks(skipped_checks: object) -> list[tuple[str, str]]`**
   - **Limits**: `CC <= 8` (target `CC = 6`), zero I/O, stdlib only.
   - **Behavior**: Requires `isinstance(skipped_checks, (tuple, list))`, validates each element is a `tuple` of length 2 where both elements are `str` with non-empty `.strip()`, and returns trimmed `(layer, reason)` tuples. Raises `ValueError` on invalid container, non-tuple entry, wrong arity, or invalid strings.

9. **`_validate_extractors(extractors: object) -> None`**
   - **Limits**: `CC <= 8` (target `CC = 4`), zero I/O, stdlib only.
   - **Behavior**: Requires `isinstance(extractors, list)`, every element passes `_require_trimmed_str`, and `extractors == sorted(set(extractors))`. Raises `ValueError` otherwise.

10. **`_validate_unchecked_layers(unchecked_layers: object) -> None`**
    - **Limits**: `CC <= 8` (target `CC = 6`), zero I/O, stdlib only.
    - **Behavior**: Requires `isinstance(unchecked_layers, list)`, every entry is a `dict` with exact keys `_UNCHECKED_KEYS`, both `"layer"` and `"reason"` pass `_require_trimmed_str`, and extracted `(layer, reason)` pairs satisfy `pairs == sorted(set(pairs))`. Raises `ValueError` otherwise.
