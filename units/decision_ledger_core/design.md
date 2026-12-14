# Unit Design: `decision_ledger_core` (v2.2)

- **Unit**: `decision_ledger_core` (Layer A — Immutable Core Floor)
- **Spec**: `units/decision_ledger_core/spec.md` (SPEC-DLC-01 through SPEC-DLC-03)
- **Signed Decisions Respected**: `d_v22_cli_decide` (duplicate-ID reject by default, `decided_by="human"`), `d_v22_strict_core_gates` (strict complexity/guard gates)
- **Language / Runtime**: Python 3.11+, stdlib only (`dataclasses`, `json`, `re`), zero I/O, zero cross-unit imports (`deps: none`)
- **Complexity Ceiling**: `CC <= 8` per function (hard cap `<= 10`)

## Non-Goals

- **No filesystem or network I/O**: Never read, write, lock, or stat `.intake-decisions.json` on disk; file I/O belongs to Layer B/C callers (e.g., CLI `zhiyimap decide`).
- **No hashing or file scanning**: Never compute SHA/content hashes or discover repository files; callers supply precomputed 12-char lowercase hex hashes.
- **No CLI parsing, formatting, or interactive prompts**: Do not parse flags, emit terminal output, or prompt for confirmation.
- **No non-human signing or override bypass**: Never permit `decided_by != "human"` in `build_decision_entry` or `merge_decisions` (Upper Wall guard).
- **No breaking changes to v2.1 API or schema**: Do not alter existing v2.1 exports (`RawSignal`, `ALLOWED_SCOPES`, `ALL_SCOPES`, `CONSTRAINT_FILENAMES`, `HASH_HEX_LENGTH`, `inventory_constraint_files`, `validate_decision_ledger`) or reject legacy v2.1 ledger entries that omit `action` or `decided_by`.
- **No third-party dependencies or cross-unit imports**: Strictly stdlib only.

## File Scope

- **Editable product file (1 file only)**: `zhiyimap/units/decision_ledger_core.py`
- **No new files, modules, or units**.

## Existing Exports Preserved (v2.1 Compatibility)

All existing public constants, types, and functions remain unchanged in signature and behavior:

- `ALLOWED_SCOPES: frozenset[str]`
- `ALL_SCOPES: frozenset[str]`
- `CONSTRAINT_FILENAMES: frozenset[str]`
- `HASH_HEX_LENGTH: int`
- `RawSignal` (`@dataclass(frozen=True)`)
- `inventory_constraint_files(path_scopes: dict[str, str], file_hashes: dict[str, str]) -> tuple[RawSignal, ...]`
- `validate_decision_ledger(ledger_rel_path: str, ledger_scope: str, ledger_json_text: str, file_hashes: dict[str, str]) -> tuple[RawSignal, ...]`

## Function List Lock

### New Module Constants

| Name | Type | Value |
| --- | --- | --- |
| `ALLOWED_DECISION_ACTIONS` | `frozenset[str]` | `frozenset({"waive", "accept", "defer"})` |
| `HUMAN_DECIDED_BY` | `str` | `"human"` |
| `_DECISION_ID_RE` | `re.Pattern[str]` | `re.compile(r"[A-Za-z0-9._:-]+")` |
| `_WRITEBACK_ENTRY_KEYS` | `frozenset[str]` | `frozenset({"id", "action", "summary", "targets", "rationale", "decided_by"})` |

### New Public Functions

1. **`build_decision_entry(*, decision_id: str, action: str, summary: str, targets: dict[str, str], rationale: str = "", decided_by: str = "human") -> dict[str, object]`**
   - **Spec**: SPEC-DLC-01
   - **Budget**: `CC <= 8` (target `CC = 7`), pure, stdlib-only, zero I/O.
   - **Validation (fail-closed with `ValueError`)**:
     - `decision_id`: must pass `_is_valid_writeback_decision_id(decision_id)` (`str` matching `[A-Za-z0-9._:-]+`).
     - `action`: must pass `_is_valid_action(action)` (`str` in `{"waive", "accept", "defer"}`).
     - `summary`: must pass `_is_nonempty_str(summary)` (`str` with non-empty `.strip()`).
     - `targets`: must pass `_validate_targets_map(targets)` (non-empty `dict`, each key a valid repo-relative POSIX path via `_is_valid_rel_posix_path`, each value a 12-char lowercase hex hash via `_is_valid_hash`).
     - `rationale`: must be `isinstance(rationale, str)` (empty string `""` allowed).
     - `decided_by`: must pass `_is_human_actor(decided_by)` (`isinstance(decided_by, str) and decided_by == "human"` — Upper Wall guard).
   - **Return Shape**: Canonical `dict[str, object]` with keys in exact order:
     ```python
     {
         "id": decision_id,
         "action": action,
         "summary": summary.strip(),
         "targets": {path: targets[path] for path in sorted(targets)},
         "rationale": rationale,
         "decided_by": HUMAN_DECIDED_BY,
     }
     ```

2. **`merge_decisions(ledger_json_text: str | None, new_entry: dict[str, object], *, overwrite: bool = False) -> str`**
   - **Spec**: SPEC-DLC-02, SPEC-DLC-03
   - **Budget**: `CC <= 8` (target `CC = 4`), pure, stdlib-only, zero I/O.
   - **Validation & Behavior (fail-closed with `ValueError`)**:
     - `overwrite`: must be `isinstance(overwrite, bool)`; otherwise raise `ValueError`.
     - `new_entry`: validated and canonicalized via `_normalize_writeback_entry(new_entry)` (enforces full SPEC-DLC-01 schema including Upper Wall `decided_by == "human"` and rejects unknown extra keys).
     - `ledger_json_text`: loaded and validated via `_load_existing_decisions(ledger_json_text)`:
       - `None` or blank/whitespace-only `str` initializes an empty ledger (`{"decisions": []}`).
       - Non-`str` (other than `None`) raises `ValueError`.
       - Non-blank `str` is parsed with `_parse_ledger_decisions` and indexed with `_index_existing_decisions`; any JSON decode error, invalid root structure, malformed existing entry (per `_validate_decision_entry`), or duplicate ID in the existing ledger raises `ValueError`.
       - Existing valid v2.1 entries (which may omit `action` or `decided_by`) are preserved unchanged.
     - Duplicate ID check: if `normalized["id"]` already exists in the ledger and `overwrite is False`, raise `ValueError`. If `overwrite is True`, replace the existing entry with `normalized`.
   - **Return Shape**: Canonical JSON string serialized with `json.dumps({"decisions": ordered}, indent=2) + "\n"`, where `ordered` is sorted ascending by `entry["id"]`.
   - **Round-Trip Guarantee (SPEC-DLC-03)**: Any string returned by `merge_decisions` parses cleanly in `validate_decision_ledger` and yields `status="verified"` for every entry whose `targets` match `file_hashes`.

### New Private Helpers

1. **`_is_valid_writeback_decision_id(value: object) -> bool`** (`CC <= 2`)
   - Returns `isinstance(value, str) and bool(_DECISION_ID_RE.fullmatch(value))`.
   - Preserves existing `_is_valid_decision_id` untouched for v2.1 read-path compatibility.
2. **`_is_valid_action(value: object) -> bool`** (`CC <= 2`)
   - Returns `isinstance(value, str) and value in ALLOWED_DECISION_ACTIONS`.
3. **`_is_human_actor(value: object) -> bool`** (`CC <= 2`)
   - Returns `isinstance(value, str) and value == HUMAN_DECIDED_BY`.
4. **`_normalize_writeback_entry(new_entry: object) -> dict[str, object]`** (`CC <= 3`)
   - Verifies `isinstance(new_entry, dict)` and rejects unknown keys (`set(new_entry.keys()) - _WRITEBACK_ENTRY_KEYS`).
   - Delegates field validation and canonicalization to `build_decision_entry(...)` (passing `decided_by=new_entry.get("decided_by")` without defaulting so a missing `decided_by` fails closed).
5. **`_index_existing_decisions(decisions: list[object]) -> dict[str, dict[str, object]]`** (`CC <= 4`)
   - Iterates `enumerate(decisions)`, validates each entry with existing `_validate_decision_entry(entry)`, rejects malformed entries or duplicate IDs with `ValueError`, and returns `{entry_id: dict(entry)}`.
6. **`_load_existing_decisions(ledger_json_text: str | None) -> dict[str, dict[str, object]]`** (`CC <= 5`)
   - Returns `{}` for `None` or whitespace-only `str`; raises `ValueError` for non-`str`; parses via `_parse_ledger_decisions` (raising `ValueError` on any error detail) and delegates to `_index_existing_decisions`.
