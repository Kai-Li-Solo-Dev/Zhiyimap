# Zhiyimap v2.2 Structure Map (Zhiyi v0.2.0 Host-Agent Mode)

> Supersedes `docs/intake_structure_map.md` for v2.2 milestone planning (`docs/intake_structure_map.md` will be updated with a v2.2 reference pointer so no dual-map drift remains).

## 1. Core Architectural Principle — Three-Tier Dichotomy (三段式二分法)

Zhiyimap is a deterministic repository fact index and verification gate, **not** a compiler or LSP replacement.

- **2-Way Split (for System)**: Draw one sharp line between what the **System** can extract and verify deterministically (zero LLM, pure Python 3.11+ stdlib) vs. what it **cannot** prove statically (which exits the System).
- **3rd Stage (for AI)**: Separate **Human** explicitly above **AI** so AI operates inside a clamped corridor:
  - **Lower Wall (System)**: Deterministic facts (`fact_id`, `source_ref`, `status`, `fingerprint`), fail-closed `unknown` / `capabilities.unchecked_layers`, and verification gates (`verify-report`, `decision_ledger`). AI may not fabricate or bypass these.
  - **Upper Wall (Human)**: Final decisions, conflict waivers, risk ownership, and scope/preset policy. AI may not overstep into human sign-off (AI may draft candidate decisions, never invoke `zhiyimap decide` on the human's behalf).
  - **Middle Corridor (AI / Skill)**: What is neither System nor Human — synthesize System facts and `unknown` blind spots into human-readable context, frame concrete trade-offs, and stop at the decision line.

## 2. Layer Separation — Immutable Core Floor vs. Pluggable Layer

### Layer A — Immutable Core Floor (Domain-Agnostic, Zero-I/O, Stdlib-Only)
All units strictly `deps: none`, zero I/O, AST McCabe `CC <= 8` (hard cap `<= 10`), zero reverse imports from CLI/glue:
1. `scope_policy_core` (`zhiyimap/units/scope_policy_core.py`): repo-relative POSIX normalization and 5-state scope classification (`ignored | core | tests | examples | docs`). *(Unchanged in v2.2)*
2. `decision_ledger_core` (`zhiyimap/units/decision_ledger_core.py`): constraint inventory + `.intake-decisions.json` fingerprint validation. *(v2.2 Update: add pure `build_decision_entry` and `merge_decisions` to close the Human → System writeback loop.)*
3. `reconcile_core` (`zhiyimap/units/reconcile_core.py`): canonical `Fact` normalization, `fact_id`, `fingerprint`, core/non-core routing, cross-category reconciliation. *(Unchanged in v2.2; zero `fact_id` or `fingerprint` churn.)*
4. `catalog_query_core` (`zhiyimap/units/catalog_query_core.py`): `list`, `get`, `importers` filtering and rendering. *(v2.2 Update: deterministic severity-first sorting + close-match hints on unknown subcategory `ValueError`.)*
5. `report_verify_core` (`zhiyimap/units/report_verify_core.py`): post-AI citation and conflict-coverage verification. *(v2.2 Update: `min_citations: int = 1` floor + malformed citation fail-closed independent of `min_citations`.)*
6. `capability_manifest_core` (`zhiyimap/units/capability_manifest_core.py`) **[NEW UNIT — Signed 20% Boundary Change `d_v22_capability_unit`]**: pure stdlib builder/validator for top-level `catalog.json` `"capabilities"` object containing `"unchecked_layers"`.

### Layer B — Pluggable Domain Extractors (Single-File Pure, Zero Global State)
Unchanged in v2.2; emit raw signals conforming to the canonical raw-signal contract:
- `md_signal_core` (`zhiyimap/units/md_signal_core.py`)
- `py_ast_signal_core` (`zhiyimap/units/py_ast_signal_core.py`)
- `env_contract_core` (`zhiyimap/units/env_contract_core.py`)
- `build_ci_core` (`zhiyimap/units/build_ci_core.py`)
- `git_signal_core` (`zhiyimap/units/git_signal_core.py`)

### Layer C — Thin I/O Shell (Glue)
- `zhiyimap/cli.py`:
  - `verify-report`: wire `--min-citations` (int, default `1`).
  - `get`: wire `--sort` (`severity | id`, default `severity`); catch `ValueError` from `catalog_query_core` cleanly on `stderr` with exit code `2` (no Python traceback) and point to `zhiyimap list`.
  - `scan`: collect environment facts (`git_available`, `git_shallow`, `enabled_extractors`, `skipped_checks`), call `capability_manifest_core.build_capability_manifest(...)`, and attach the returned dict strictly under top-level key `catalog["capabilities"]` (which contains `unchecked_layers`).
  - `decide` **[NEW CLI API — Signed 20% Boundary Change `d_v22_cli_decide`]**: human-invoked subcommand (`zhiyimap decide <decision_id> <action> --source-ref <path> --reason <text> [--repo <dir>] [--overwrite]`) that normalizes `--source-ref` via `scope_policy_core.normalize_path`, computes `sha256(file_bytes)[:12]`, builds/merges via `decision_ledger_core`, and writes `.intake-decisions.json` with `decided_by="human"` metadata.
- `action.yml`: expose optional `min-citations` input (default `'1'`) for `command: verify-report`.

## 3. Locked Unit Contracts for v2.2 Pipeline (KP1 → KP4)

1. **`report_verify_core`** (`zhiyimap/units/report_verify_core.py` | `deps: none` | `CC <= 8`):
   - Add keyword-only parameter `min_citations: int = 1` to `verify_report(...)` (reject `min_citations < 0` or `bool` with `ValueError`).
   - **Malformed citations fail-closed independently of `min_citations`**: detect structurally malformed bracketed citation tokens (e.g., duplicated prefix `[sub.cat:sub.cat:0123456789ab]` or truncated/non-hex hash `[sub.cat:xyz]`) and record them as failures even when `min_citations=0`.
   - Fail when `len(valid_cited_fact_ids) < min_citations` with explicit summary message.
   - Preserve all v2.1 return fields and behavior when `min_citations=0` and citations are well-formed.

2. **`catalog_query_core`** (`zhiyimap/units/catalog_query_core.py` | `deps: none` | `CC <= 8`):
   - Add keyword-only parameter `sort_by: str = "severity"` to `query_facts(...)` accepting strictly `"severity"` or `"id"` (reject any other value with `ValueError`).
   - When `sort_by == "severity"`:
     - `hotspots.complexity`: sort by `data.get("cc", 0)` descending, tie-break by `fact_id` ascending.
     - `git.churn`: sort by `data.get("commits", 0)` descending, tie-break by `fact_id` ascending.
     - `git.cochange`: sort by `data.get("jaccard", 0.0)` descending, tie-break by `fact_id` ascending.
     - All other subcategories: deterministically fall back to `fact_id` ascending.
   - When `sort_by == "id"`: sort all facts by `fact_id` ascending (v2.1 behavior).
   - Keep `ValueError` as the exception type for unknown subcategory keys (backward compatible) and append close-match suggestions (via `difflib.get_close_matches`) plus hint to run `zhiyimap list`.

3. **`capability_manifest_core`** (`zhiyimap/units/capability_manifest_core.py` | `deps: none` | `CC <= 8`):
   - Pure function `build_capability_manifest(*, git_available: bool, git_shallow: bool, git_commits_requested: int, git_commits_observed: int, enabled_extractors: tuple[str, ...] | list[str], skipped_checks: tuple[tuple[str, str], ...] | list[tuple[str, str]] = ()) -> dict[str, object]`.
   - Fail-closed contradiction validation (`ValueError`):
     - `git_available is False` while `git_shallow is True` or `git_commits_observed > 0`.
     - Negative `git_commits_requested` or `git_commits_observed`.
     - Empty/non-string extractor name or empty/non-string skipped-check `(layer, reason)`.
   - Deterministic output schema (attached strictly at top-level `catalog["capabilities"]`):
     ```json
     {
       "schema_version": "1.0",
       "extractors": ["build_ci", "env_contract", "git", "md", "py_ast"],
       "git": {"available": true, "shallow": false, "commits_requested": 30, "commits_observed": 30},
       "unchecked_layers": [{"layer": "git.history", "reason": "..."}]
     }
     ```
   - Automatically populates `unchecked_layers` (sorted by `(layer, reason)`) when `git_available is False`, `git_shallow is True`, `git_commits_observed < git_commits_requested`, or any `skipped_checks` are present.
   - Pure validator `validate_capability_manifest(manifest: dict[str, object]) -> None` verifying schema fail-closed.

4. **`decision_ledger_core`** (`zhiyimap/units/decision_ledger_core.py` | `deps: none` | `CC <= 8`):
   - Keep `deps: none` (`source_ref` is normalized by `cli.py` via `scope_policy_core.normalize_path` before calling `decision_ledger_core`; `decision_ledger_core` still rejects empty, absolute, or `..`-containing `source_ref` fail-closed).
   - Pure `build_decision_entry(*, decision_id: str, action: str, source_ref: str, expected_hash: str, reason: str, decided_by: str = "human") -> dict[str, str]`:
     - Validate `decision_id` (non-empty `[A-Za-z0-9._:-]+`), `action in {"waive", "accept", "defer"}`, `expected_hash` (strict 12 lowercase hex chars), non-empty `reason`, and `decided_by == "human"` (fail-closed guard reinforcing the Upper Wall).
   - Pure `merge_decisions(existing: list[dict[str, object]], new_entry: dict[str, str], *, overwrite: bool = False) -> list[dict[str, object]]`:
     - Validate `existing` is a list of valid dicts with unique `decision_id`s (fail-closed `ValueError` on malformed ledger).
     - On duplicate `decision_id`: raise `ValueError` by default (`overwrite=False`); replace only when `overwrite=True`.
     - Return canonical list sorted ascending by `decision_id`.

## 4. Non-Goals & Approved File Allowlist (Anti-Expansion)

- **No compiler/LSP work**: No type-checking, no non-Python AST parsers in v2.2.
- **Zero `fact_id` / `fingerprint` churn**: Existing v2.0/v2.1 `fact_id` and `fingerprint` outputs remain 100% backward-compatible.
- **Zero third-party runtime dependencies**: Pure Python 3.11+ stdlib only.
- **No `zhiyimap diff` in v2.2**: Deferred to v2.3.
- **Approved File Allowlist**:
  - Core units: `zhiyimap/units/{report_verify_core,catalog_query_core,capability_manifest_core,decision_ledger_core}.py`
  - Unit specs/designs/cases: `specs/<unit>/{spec,design}.md` and `units/<unit>/{spec,design,cases}.*` + `acceptance.json`
  - Tests: `tests/test_{report_verify_core,catalog_query_core,capability_manifest_core,decision_ledger_core,cli}.py`
  - Glue & CI: `zhiyimap/cli.py`, `action.yml`
  - Release & Map sync: `pyproject.toml`, `zhiyimap/__init__.py`, `structure_map.md`, `docs/intake_structure_map.md`, `zhiyi.toml`, `.zhiyi/decisions.json`

## 5. Signed 20% Boundary Decisions (`zhiyi decide`)

All 4 Human-approved boundary decisions are recorded in `.zhiyi/decisions.json`:
1. `d_v22_capability_unit`: Approved adding `capability_manifest_core` as a standalone Layer A unit and attaching `capabilities` (containing `unchecked_layers`) at `catalog.json` top level.
2. `d_v22_min_citations_default`: Approved breaking default `min_citations=1` on `verify-report` (with `--min-citations 0` opt-out; malformed citations always fail-closed).
3. `d_v22_cli_decide`: Approved adding `zhiyimap decide` (duplicate IDs rejected unless `--overwrite`, `decided_by="human"`), `--sort`, `--min-citations`, and `action.yml` `min-citations`.
4. `d_v22_strict_core_gates`: Approved setting `zhiyi.toml` `gates.complexity = "block"` and `gates.guard = "block"` while leaving uninstalled external tools (`zhiyilink`, `zhiyienv`) honestly disclosed as `unchecked`.

## 6. Verification & Acceptance Criteria

- All existing 949 unit tests + new unit & CLI tests pass (`pytest tests/`).
- Every function in the 4 core units stays `CC <= 8` (hard cap `<= 10`) with zero I/O and zero reverse imports.
- `zhiyi verify --json` passes on all active gates (`complexity=error`, `guard=error`), with any missing optional external tools (`zhiyilink`, `zhiyienv`) honestly disclosed in `unchecked`.
- Isolated smoke test in a **temporary copy** of the repo (never mutating the live repo's `.intake-decisions.json`) confirms: 0-citation report fails by default and passes with `--min-citations 0`; malformed citation fails even with `--min-citations 0`; invalid `get` key exits `2` cleanly without traceback; `hotspots.complexity` sorts highest `CC` first; `catalog.json` includes `capabilities.unchecked_layers`; `zhiyimap decide` writes a valid fingerprinted decision verified by `decision_ledger_core`.
