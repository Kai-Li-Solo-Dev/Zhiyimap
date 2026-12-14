# Unit Spec: `capability_manifest_core` (v2.2)

- **Unit**: `capability_manifest_core` (Layer A — Immutable Core Floor, New Unit)
- **Language**: Python 3.11+ (stdlib only, zero I/O)
- **Dependencies**: None
- **Complexity Ceiling**: `CC <= 8` (hard cap `<= 10`) per function

## Goal
Provide a pure, fail-closed builder and validator for top-level `catalog["capabilities"]` so Zhiyimap honestly discloses scan capabilities and `unchecked_layers` (shallow git clone, missing git, disabled extractors, or skipped checks).

## Numbered Requirements
- **SPEC-CMC-01 (Contradiction & Type Validation)**: `build_capability_manifest(*, git_available: bool, git_shallow: bool, git_commits_requested: int, git_commits_observed: int, enabled_extractors: tuple[str, ...] | list[str], skipped_checks: tuple[tuple[str, str], ...] | list[tuple[str, str]] = ()) -> dict[str, object]` rejects non-bool flags, bool/negative ints, contradictory git states (`git_available=False` with `git_shallow=True` or `git_commits_observed > 0`), and invalid/empty extractor names or skipped_checks tuples with `ValueError`.
- **SPEC-CMC-02 (Canonical Output Schema)**: Return deterministic dict with keys `"schema_version": "1.0"`, `"extractors"` (sorted unique trimmed list), `"git"` (`{"available", "shallow", "commits_requested", "commits_observed"}`), and `"unchecked_layers"` (sorted unique list of `{"layer": str, "reason": str}` sorted by `(layer, reason)`).
- **SPEC-CMC-03 (Automatic Honest Disclosure)**: Automatically include `unchecked_layers` entries when `git_available is False`, `git_shallow is True`, `git_available is True and git_commits_observed < git_commits_requested`, plus all `skipped_checks`.
- **SPEC-CMC-04 (Schema Validator)**: `validate_capability_manifest(manifest: object) -> None` validates all required keys, types, and git contradiction invariants fail-closed with `ValueError`.

## Boundaries & Non-Goals
- Pure Python stdlib only, zero I/O, zero subprocess calls.
- Does NOT run `git` commands.
