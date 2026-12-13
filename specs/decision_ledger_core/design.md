# Design: `decision_ledger_core`

## 1. Module Overview
- **Target File**: `decision_ledger_core.py`
- **Python Version**: 3.11+
- **Allowed Imports**: stdlib only — `from dataclasses import dataclass`, `import json`, `import re`.
- **Forbidden**: file/network/subprocess I/O, `hashlib`/`sha256`, `fact_id` generation, external dependencies.
- **Complexity Budget**: EVERY function and helper MUST stay strictly at cyclomatic complexity `CC <= 8` under the AST McCabe formula:
  `1 + count(If, For, AsyncFor, While, Try, ExceptHandler, With, AsyncWith, IfExp, Match) + sum(max(0, len(values) - 1) for BoolOp)`.

## 2. Public Constants & Internal Regex
- `ALLOWED_SCOPES: frozenset[str] = frozenset({"core", "tests", "examples", "docs"})`
- `ALL_SCOPES: frozenset[str] = frozenset({"ignored", "core", "tests", "examples", "docs"})`
- `CONSTRAINT_FILENAMES: frozenset[str] = frozenset({"AGENTS.md", "CLAUDE.md", "CONTRIBUTING.md", "SKILL.md", "acceptance.json", "zhiyi.toml", ".intake-decisions.json", ".cursorrules", ".clinerules", "copilot-instructions.md"})`
- `HASH_HEX_LENGTH: int = 12`
- `_HASH_RE: re.Pattern[str] = re.compile(r"[0-9a-f]{12}")` — always validated via `_HASH_RE.fullmatch(value)` (NOT `re.match` with `$`, so trailing `\n` is strictly rejected).

## 3. Data Model: `RawSignal`
Frozen 9-field dataclass with exact field names and order:
```python
@dataclass(frozen=True)
class RawSignal:
    category: str
    subcategory: str
    scope: str
    status: str
    source_ref: str
    summary: str
    join_keys: tuple[str, ...]
    raw_fingerprint_input: str
    data: dict[str, object]
```

## 4. Public Function Signatures
1. `inventory_constraint_files(path_scopes: dict[str, str], file_hashes: dict[str, str]) -> tuple[RawSignal, ...]`
2. `validate_decision_ledger(ledger_rel_path: str, ledger_scope: str, ledger_json_text: str, file_hashes: dict[str, str]) -> tuple[RawSignal, ...]`

## 5. Validation Contracts (Fail-Closed `ValueError`)
All public functions validate their inputs before any processing and raise `ValueError` on any contract violation:
- `_is_nonempty_str(value: object) -> bool` (`CC = 2`): `isinstance(value, str) and bool(value.strip())`.
- `_is_valid_hash(value: object) -> bool` (`CC = 2`): `isinstance(value, str) and bool(_HASH_RE.fullmatch(value))`.
- `_is_valid_decision_id(value: object) -> bool` (`CC = 3`): `isinstance(value, str) and bool(value) and value == value.strip()` (non-empty, no leading/trailing whitespace; exact value preserved).
- `_has_forbidden_path_chars(path: str) -> bool` (`CC = 4`): returns `True` if `path.startswith("/")`, `path.endswith("/")`, `"\\" in path`, or `"//" in path`.
- `_is_valid_rel_posix_path(value: object) -> bool` (`CC = 5`):
  1. `isinstance(value, str)` and non-empty (`bool(value)`) and `value == value.strip()` (no leading/trailing whitespace).
  2. `not _has_forbidden_path_chars(value)` (no leading/trailing `/`, no `\`, no `//`).
  3. `".." not in value.split("/")` (no `..` path segment; filenames containing `..` like `foo..bar` are allowed because the segment is not `".."`).
- `_validate_path_scopes(path_scopes: object) -> None` (`CC = 6`):
  - `path_scopes` must be a `dict`; otherwise raise `ValueError`.
  - Every key must satisfy `_is_nonempty_str(key)`; otherwise raise `ValueError`.
  - Every value must be a `str` in `ALL_SCOPES`; otherwise raise `ValueError`.
- `_validate_file_hashes(file_hashes: object) -> None` (`CC = 5`):
  - `file_hashes` must be a `dict`; otherwise raise `ValueError`.
  - Every key must satisfy `_is_nonempty_str(key)`; otherwise raise `ValueError`.
  - Every value must be a `str` (invalid hash formats are allowed here so they yield fail-closed `status="unknown"` signals instead of crashing); otherwise raise `ValueError`.
- `_validate_ledger_inputs(ledger_rel_path: object, ledger_scope: object, ledger_json_text: object, file_hashes: object) -> None` (`CC = 5`):
  - `_is_valid_rel_posix_path(ledger_rel_path)` must be `True`; otherwise raise `ValueError`.
  - `isinstance(ledger_scope, str) and ledger_scope in ALLOWED_SCOPES` (rejects `"ignored"` and unknown scopes); otherwise raise `ValueError`.
  - `isinstance(ledger_json_text, str)` must be `True`; otherwise raise `ValueError`.
  - Calls `_validate_file_hashes(file_hashes)`.

## 6. Behavior: `inventory_constraint_files`
Helper decomposition:
- `inventory_constraint_files(path_scopes, file_hashes)` (`CC = 4`):
  1. Call `_validate_path_scopes(path_scopes)` and `_validate_file_hashes(file_hashes)`.
  2. Iterate `path` in `sorted(path_scopes)` (ascending lexicographical order).
  3. Compute `scope = path_scopes[path]` and `basename = path.rsplit("/", 1)[-1]`.
  4. Skip if `scope == "ignored"` or `basename not in CONSTRAINT_FILENAMES` (exact case-sensitive basename match).
  5. Append `_build_constraint_file_signal(path, scope, basename, file_hashes.get(path))`.
  6. Return `tuple(signals)`.

- `_build_constraint_file_signal(path: str, scope: str, basename: str, file_hash: str | None) -> RawSignal` (`CC = 2`):
  - **Valid hash** (`_is_valid_hash(file_hash)` is `True`):
    - `category = "constraints"`
    - `subcategory = "constraints.rules"`
    - `scope = scope`
    - `status = "verified"`
    - `source_ref = path`
    - `summary = f"Constraint file {path} ({basename}) verified"`
    - `join_keys = (path,)`
    - `raw_fingerprint_input = f"constraint_file|{path}|{scope}|{file_hash}"`
    - `data = {"path": path, "basename": basename, "file_hash": file_hash}`
  - **Missing or invalid hash** (`file_hash is None` or fails `_is_valid_hash`):
    - `category = "constraints"`
    - `subcategory = "constraints.unknowns"`
    - `scope = scope`
    - `status = "unknown"`
    - `source_ref = path`
    - `summary = f"Constraint file {path} ({basename}) has missing or invalid file hash"`
    - `join_keys = (path,)`
    - `raw_fingerprint_input = f"constraint_file_unknown|{path}|{scope}|missing_or_invalid_file_hash"`
    - `data = {"path": path, "basename": basename, "reason": "missing_or_invalid_file_hash"}`

## 7. Behavior: `validate_decision_ledger`
Helper decomposition (every helper strictly `CC <= 6`):

1. `_parse_ledger_decisions(ledger_json_text: str) -> tuple[list[object] | None, str | None]` (`CC = 6`):
   - `json.loads(ledger_json_text)` raises `json.JSONDecodeError` -> `(None, "json_decode_error")`
   - `not isinstance(root, dict)` -> `(None, "root_not_object")`
   - `"decisions" not in root` -> `(None, "missing_decisions_key")`
   - `not isinstance(root["decisions"], list)` -> `(None, "decisions_not_list")`
   - Otherwise -> `(root["decisions"], None)`

2. `_build_invalid_ledger_signal(ledger_rel_path: str, ledger_scope: str, detail: str) -> RawSignal` (`CC = 1`):
   - `category = "constraints"`
   - `subcategory = "constraints.unknowns"`
   - `scope = ledger_scope`
   - `status = "unknown"`
   - `source_ref = ledger_rel_path`
   - `summary = f"Decision ledger {ledger_rel_path} is invalid: {detail}"`
   - `join_keys = (ledger_rel_path,)`
   - `raw_fingerprint_input = f"ledger_invalid|{ledger_rel_path}|{detail}"`
   - `data = {"reason": "invalid_ledger_json", "detail": detail}`

3. `_validate_targets_map(targets: object) -> bool` (`CC = 6`):
   - Must be a non-empty `dict`.
   - Every key must satisfy `_is_valid_rel_posix_path(key)`.
   - Every value must satisfy `_is_valid_hash(value)`.

4. `_extract_entry_ref(entry: object, idx: int) -> str` (`CC = 3`):
   - If `isinstance(entry, dict)` and `_is_valid_decision_id(entry.get("id"))`: return `entry["id"]`.
   - Otherwise: return `f"index:{idx}"`.

5. `_validate_decision_entry(entry: object) -> tuple[tuple[str, str, dict[str, str], str] | None, str | None]` (`CC = 6`):
   Checked strictly in this order:
   1. `not isinstance(entry, dict)` -> `(None, "entry_not_object")`
   2. `not _is_valid_decision_id(entry.get("id"))` -> `(None, "invalid_id")`
   3. `not _is_nonempty_str(entry.get("summary"))` -> `(None, "invalid_summary")`
   4. `not _validate_targets_map(entry.get("targets"))` -> `(None, "invalid_targets")`
   5. `rationale = entry.get("rationale", "")`; `not isinstance(rationale, str)` -> `(None, "invalid_rationale")`
   6. Otherwise -> `((entry_id, summary, targets, rationale), None)`

6. `_build_malformed_entry_signal(ledger_rel_path: str, ledger_scope: str, idx: int, entry_ref: str, detail: str) -> RawSignal` (`CC = 1`):
   - `category = "constraints"`
   - `subcategory = "constraints.unknowns"`
   - `scope = ledger_scope`
   - `status = "unknown"`
   - `source_ref = f"{ledger_rel_path}#{entry_ref}"`
   - `summary = f"Malformed decision entry at index {idx} in {ledger_rel_path}: {detail}"`
   - `join_keys = (ledger_rel_path,)`
   - `raw_fingerprint_input = f"decision_malformed|{ledger_rel_path}|{idx}|{detail}"`
   - `data = {"reason": "malformed_decision_entry", "index": idx, "detail": detail}`

7. `_build_duplicate_id_signal(ledger_rel_path: str, ledger_scope: str, idx: int, entry_id: str) -> RawSignal` (`CC = 1`):
   - `category = "constraints"`
   - `subcategory = "constraints.unknowns"`
   - `scope = ledger_scope`
   - `status = "unknown"`
   - `source_ref = f"{ledger_rel_path}#{entry_id}"`
   - `summary = f"Duplicate decision id {entry_id} at index {idx} in {ledger_rel_path}"`
   - `join_keys = (ledger_rel_path, entry_id)`
   - `raw_fingerprint_input = f"decision_duplicate|{ledger_rel_path}|{entry_id}|{idx}"`
   - `data = {"reason": "duplicate_decision_id", "decision_id": entry_id, "index": idx}`

8. `_evaluate_targets(targets: dict[str, str], file_hashes: dict[str, str]) -> tuple[list[str], list[dict[str, str]], list[str], list[dict[str, str]]]` (`CC = 5`):
   - Iterates `target_path` in `sorted(targets.keys())`:
     - `target_path not in file_hashes` -> append `target_path` to `missing_targets`.
     - Else `actual = file_hashes[target_path]`:
       - `not _is_valid_hash(actual)` -> append `{"path": target_path, "actual": actual}` to `invalid_actual_hashes`.
       - `actual != targets[target_path]` -> append `{"path": target_path, "expected": targets[target_path], "actual": actual}` to `drifted_targets`.
       - Else -> append `target_path` to `matched_targets`.
   - Returns `(matched_targets, drifted_targets, missing_targets, invalid_actual_hashes)`.

9. `_determine_decision_status(drifted_targets: list[dict[str, str]], missing_targets: list[str], invalid_actual_hashes: list[dict[str, str]]) -> str` (`CC = 4`):
   - Strict fail-closed precedence:
     1. If `invalid_actual_hashes` is non-empty -> `"unknown"` (overrides `stale`).
     2. Else if `missing_targets` or `drifted_targets` is non-empty -> `"stale"`.
     3. Else -> `"verified"`.

10. `_build_decision_signal(ledger_rel_path: str, ledger_scope: str, entry_id: str, summary_text: str, targets: dict[str, str], rationale: str, file_hashes: dict[str, str]) -> RawSignal` (`CC = 1`):
    - Calls `_evaluate_targets` and `_determine_decision_status`.
    - `sorted_targets = sorted(targets.keys())`
    - `target_pairs = ",".join(f"{t}={targets[t]}" for t in sorted_targets)`
    - Returns `RawSignal`:
      - `category = "constraints"`
      - `subcategory = "constraints.decisions"`
      - `scope = ledger_scope`
      - `status = status`
      - `source_ref = f"{ledger_rel_path}#{entry_id}"`
      - `summary = f"Decision {entry_id} ({status}): {summary_text}"`
      - `join_keys = (entry_id, *sorted_targets)`
      - `raw_fingerprint_input = f"decision|{ledger_rel_path}|{entry_id}|{status}|{target_pairs}"`
      - `data = {"decision_id": entry_id, "decision_summary": summary_text, "rationale": rationale, "matched_targets": matched_targets, "drifted_targets": drifted_targets, "missing_targets": missing_targets, "invalid_actual_hashes": invalid_actual_hashes}`

11. `_process_decision_entry(ledger_rel_path: str, ledger_scope: str, idx: int, entry: object, seen_ids: set[str], file_hashes: dict[str, str]) -> RawSignal` (`CC = 4`):
    - Runs `_validate_decision_entry(entry)` FIRST (before duplicate check; malformed entries do NOT add their `id` to `seen_ids`).
    - If malformed -> return `_build_malformed_entry_signal(...)`.
    - If `entry_id in seen_ids` -> return `_build_duplicate_id_signal(...)`.
    - Otherwise `seen_ids.add(entry_id)` and return `_build_decision_signal(...)`.

12. `validate_decision_ledger(ledger_rel_path, ledger_scope, ledger_json_text, file_hashes)` (`CC = 3`):
    - Call `_validate_ledger_inputs(...)`.
    - Call `decisions, error_detail = _parse_ledger_decisions(ledger_json_text)`.
    - If `error_detail is not None`: return `(_build_invalid_ledger_signal(ledger_rel_path, ledger_scope, error_detail),)`.
    - Iterate `enumerate(decisions)` in input order, calling `_process_decision_entry(...)` for each entry.
    - Empty `decisions: []` naturally returns `()`.

## 8. Cyclomatic Complexity Audit Summary
| Function | Expected CC | Limit |
|---|---:|---:|
| `_is_nonempty_str` | 2 | <= 8 |
| `_is_valid_hash` | 2 | <= 8 |
| `_is_valid_decision_id` | 3 | <= 8 |
| `_has_forbidden_path_chars` | 4 | <= 8 |
| `_is_valid_rel_posix_path` | 5 | <= 8 |
| `_validate_path_scopes` | 6 | <= 8 |
| `_validate_file_hashes` | 5 | <= 8 |
| `_validate_ledger_inputs` | 5 | <= 8 |
| `_build_constraint_file_signal` | 2 | <= 8 |
| `inventory_constraint_files` | 4 | <= 8 |
| `_parse_ledger_decisions` | 6 | <= 8 |
| `_build_invalid_ledger_signal` | 1 | <= 8 |
| `_validate_targets_map` | 6 | <= 8 |
| `_extract_entry_ref` | 3 | <= 8 |
| `_validate_decision_entry` | 6 | <= 8 |
| `_build_malformed_entry_signal` | 1 | <= 8 |
| `_build_duplicate_id_signal` | 1 | <= 8 |
| `_evaluate_targets` | 5 | <= 8 |
| `_determine_decision_status` | 4 | <= 8 |
| `_build_decision_signal` | 1 | <= 8 |
| `_process_decision_entry` | 4 | <= 8 |
| `validate_decision_ledger` | 3 | <= 8 |
