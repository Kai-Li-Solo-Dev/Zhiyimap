# Unit 7 Spec: `decision_ledger_core`

- **Language**: Python 3.11+
- **Dependencies**: None (stdlib only: `dataclasses`, `json`, `re`; zero file/network/subprocess I/O, zero `sha256`/`hashlib` hashing, zero `fact_id` generation)
- **Role in Architecture**: Pure constraint-file inventory (`AGENTS.md`, `CLAUDE.md`, `CONTRIBUTING.md`, `SKILL.md`, `acceptance.json`, `zhiyi.toml`, `.intake-decisions.json`, etc.) and `.intake-decisions.json` fingerprint validator comparing expected target hashes against pre-computed `file_hashes` supplied by `intake_io` (`verified` / `stale` / `unknown`).

## Constants & Valid Inputs
- `ALLOWED_SCOPES = frozenset({"core", "tests", "examples", "docs"})`
- `ALL_SCOPES = frozenset({"ignored", "core", "tests", "examples", "docs"})`
- `CONSTRAINT_FILENAMES = frozenset({"AGENTS.md", "CLAUDE.md", "CONTRIBUTING.md", "SKILL.md", "acceptance.json", "zhiyi.toml", ".intake-decisions.json", ".cursorrules", ".clinerules", "copilot-instructions.md"})`
- `HASH_HEX_LENGTH = 12` (valid hash format: 12 lowercase hexadecimal characters `^[0-9a-f]{12}$`)

## Output Contract: `RawSignal` (frozen dataclass)
Same 9-field raw-signal schema as Units 2–6 (no `fact_id`, no `sha256`):
- `category: str` — always `"constraints"`
- `subcategory: str` — `"constraints.rules"` | `"constraints.decisions"` | `"constraints.unknowns"`
- `scope: str` — must be in `ALLOWED_SCOPES`
- `status: str` — `"verified"` | `"stale"` | `"unknown"`
- `source_ref: str`
- `summary: str`
- `join_keys: tuple[str, ...]`
- `raw_fingerprint_input: str`
- `data: dict[str, object]`

## Shared Validation Contract (Fail-Closed `ValueError`)
- `path_scopes` must be a `dict` whose keys are non-empty non-whitespace `str` and whose values are `str` in `ALL_SCOPES`; otherwise raise `ValueError`.
- `file_hashes` must be a `dict` whose keys are non-empty non-whitespace `str` and whose values are `str`; otherwise raise `ValueError`.
- `ledger_rel_path` must be a valid repo-relative POSIX path (`str`, non-empty, no leading/trailing whitespace, no leading/trailing `/`, no `\`, no `//`, no `..` segment); otherwise raise `ValueError`.
- `ledger_scope` must be a `str` in `ALLOWED_SCOPES` (rejects `"ignored"`); otherwise raise `ValueError`.
- `ledger_json_text` must be a `str`; otherwise raise `ValueError`.

## Required Pure Functions

1. `inventory_constraint_files(path_scopes: dict[str, str], file_hashes: dict[str, str]) -> tuple[RawSignal, ...]`
   - **Fail-closed (`ValueError`)**: invalid `path_scopes` or `file_hashes`.
   - Selects every `(path, scope)` from `path_scopes` where `scope != "ignored"` and the path's basename (`path.rsplit("/", 1)[-1]`) is in `CONSTRAINT_FILENAMES`.
   - Processes matched paths in ascending lexicographical order of `path`:
     - Looks up `file_hash = file_hashes.get(path)`.
     - If `file_hash` is missing or does not match `^[0-9a-f]{12}$`:
       - Emit 1 `RawSignal`: `category="constraints"`, `subcategory="constraints.unknowns"`, `scope=scope`, `status="unknown"`, `source_ref=path`, `join_keys=(path,)`, `data={"path": path, "basename": basename, "reason": "missing_or_invalid_file_hash"}`.
     - Else:
       - Emit 1 `RawSignal`: `category="constraints"`, `subcategory="constraints.rules"`, `scope=scope`, `status="verified"`, `source_ref=path`, `join_keys=(path,)`, `data={"path": path, "basename": basename, "file_hash": file_hash}`.
   - Returns deterministic tuple of signals in ascending `path` order.

2. `validate_decision_ledger(ledger_rel_path: str, ledger_scope: str, ledger_json_text: str, file_hashes: dict[str, str]) -> tuple[RawSignal, ...]`
   - **Fail-closed (`ValueError`)**: invalid `ledger_rel_path`, `ledger_scope`, `ledger_json_text`, or `file_hashes`.
   - Parses `ledger_json_text` with `json.loads`:
     - If `json.JSONDecodeError`, or root is not a `dict`, or `"decisions"` key is missing, or `root["decisions"]` is not a `list`:
       - Return 1 fail-closed `RawSignal` (`category="constraints"`, `subcategory="constraints.unknowns"`, `scope=ledger_scope`, `status="unknown"`, `source_ref=ledger_rel_path`, `join_keys=(ledger_rel_path,)`, `data={"reason": "invalid_ledger_json", "detail": ...}`).
   - Iterates over `decisions` in input order, tracking seen `decision_id` values:
     - Each valid entry must be a `dict` with:
       - `id`: non-empty, non-whitespace `str` (stripped or exact — specify in `design.md`)
       - `summary`: non-empty, non-whitespace `str`
       - `targets`: non-empty `dict` where every key is a valid non-empty repo-relative POSIX path (`str`) and every value is a `str` matching `^[0-9a-f]{12}$`
       - optional `rationale`: `str` (default `""`; if present and not `str`, entry is malformed)
     - If an entry is malformed → emit 1 `RawSignal` (`subcategory="constraints.unknowns"`, `scope=ledger_scope`, `status="unknown"`, `source_ref=f"{ledger_rel_path}#{entry_ref}"`, `data={"reason": "malformed_decision_entry", "index": idx, "detail": ...}`).
     - If `entry_id` was already seen earlier in the ledger → emit 1 `RawSignal` (`subcategory="constraints.unknowns"`, `scope=ledger_scope`, `status="unknown"`, `source_ref=f"{ledger_rel_path}#{entry_id}"`, `data={"reason": "duplicate_decision_id", "decision_id": entry_id, "index": idx}`).
     - Otherwise evaluate every `(target_path, expected_hash)` in sorted `target_path` order against `file_hashes`:
       - Missing from `file_hashes` → append `target_path` to `missing_targets`.
       - Present in `file_hashes` but actual value fails `^[0-9a-f]{12}$` → append `{"path": target_path, "actual": actual}` to `invalid_actual_hashes`.
       - Present and valid hex, but `actual != expected_hash` → append `{"path": target_path, "expected": expected_hash, "actual": actual}` to `drifted_targets`.
       - Present and `actual == expected_hash` → append `target_path` to `matched_targets`.
     - Status precedence (strict fail-closed):
       1. `invalid_actual_hashes` non-empty → `status = "unknown"`
       2. `missing_targets` or `drifted_targets` non-empty → `status = "stale"`
       3. otherwise → `status = "verified"`
     - Emit 1 `RawSignal` (`category="constraints"`, `subcategory="constraints.decisions"`, `scope=ledger_scope`, `status=status`, `source_ref=f"{ledger_rel_path}#{entry_id}"`, `join_keys=(entry_id, *sorted(targets.keys()))`, `data={"decision_id": entry_id, "decision_summary": summary, "rationale": rationale, "matched_targets": matched_targets, "drifted_targets": drifted_targets, "missing_targets": missing_targets, "invalid_actual_hashes": invalid_actual_hashes}`).
   - If `decisions` is an empty list `[]`, return `()`.

- Keep EVERY function strictly at cyclomatic complexity `<= 10`.
