# Unit 6 Spec: `git_signal_core`

- **Language**: Python 3.11+
- **Dependencies**: None (stdlib only: `collections`, `dataclasses`, `itertools`, `re`; zero file/network/subprocess I/O, zero `sha256` hashing, zero `fact_id` generation)
- **Role in Architecture**: Pure parser for `git status --porcelain` and `git log --name-only` text outputs (captured by `intake_io`), computing working-tree state, per-file churn hotspots, and core file co-change pairs while consuming pre-computed `path_scopes` from Unit 1 (`scope_policy_core`).

## Constants & Valid Inputs
- `ALLOWED_SCOPES = frozenset({"core", "tests", "examples", "docs"})`
- `ALL_SCOPES = frozenset({"ignored", "core", "tests", "examples", "docs"})`
- `DEFAULT_COMMIT_DELIMITER = "---COMMIT---"`
- `DEFAULT_CHURN_THRESHOLD = 3`
- `DEFAULT_COCHANGE_MIN_COUNT = 2`
- `DEFAULT_MAX_FILES_PER_COMMIT = 20`

## Output Contract: `RawSignal` (frozen dataclass)
Same 9-field raw-signal schema as Units 2–5 (no `fact_id`, no `sha256`):
- `category: str` — always `"git"`
- `subcategory: str` — `"git.working_tree"` | `"git.churn"` | `"git.cochange"` | `"git.unknowns"`
- `scope: str` — must be in `ALLOWED_SCOPES`
- `status: str` — `"verified"` | `"gap"` | `"unknown"`
- `source_ref: str`
- `summary: str`
- `join_keys: tuple[str, ...]`
- `raw_fingerprint_input: str`
- `data: dict[str, object]`

## Shared Validation Contract (Fail-Closed `ValueError`)
- `path_scopes` must be a `dict` whose keys are non-empty `str` and whose values are `str` in `ALL_SCOPES`; otherwise raise `ValueError`.
- Path scope lookup rule: if a normalized POSIX path exists in `path_scopes`, use its scope; if absent (e.g., historically deleted/renamed file or untracked file not yet indexed), default to `"core"`. If its resolved scope is `"ignored"`, exclude it from working-tree counts, churn, and co-change.

## Required Pure Functions

1. `parse_git_status_porcelain(status_text: str, path_scopes: dict[str, str]) -> tuple[RawSignal, ...]`
   - **Fail-closed (`ValueError`)**: `status_text` is not `str`, or `path_scopes` is invalid.
   - Parses `git status --porcelain` lines (ignoring empty lines):
     - Standard format: 2-char status code `XY`, a single space at index 2, then path payload (length >= 4, `line[2] == " "`, non-empty path).
     - Any non-empty line failing this structure emits 1 fail-closed `RawSignal` (`subcategory="git.unknowns"`, `scope="core"`, `status="unknown"`, `data={"reason": "malformed_status_line", "line": line}`).
     - Handles rename/copy entries (`" -> "` in path payload, e.g., `R  old.py -> new.py`, taking the destination path for scope lookup and recording `{"from": old, "to": new}` in `renamed`).
     - Strips surrounding double quotes if git quoted a path (e.g. `"path with space.py"`).
     - Classifies entries into sorted unique lists (after excluding `"ignored"` paths):
       - `untracked`: `XY == "??"`
       - `renamed`: `'R'` or `'C'` in `XY` and `" -> "` present
       - `deleted`: `'D'` in `XY` (and not renamed)
       - `modified`: all other valid status codes (e.g. `M`, `A`, `U`, `T`)
   - Always emits 1 `git.working_tree` `RawSignal` (`scope="core"`, `source_ref="git:status"`, `status="verified"` when `total_dirty == 0` else `"gap"`):
     - `data={"is_clean": total_dirty == 0, "total_dirty": total_dirty, "modified": [...], "untracked": [...], "deleted": [...], "renamed": [...], "by_scope": {scope: count}}` (only non-zero scopes or all 4 scopes deterministically — specify clearly in `design.md`).
   - Returns `(working_tree_signal, *unknown_signals)` (deterministic order).

2. `parse_git_log_name_only(log_text: str, path_scopes: dict[str, str], *, commit_delimiter: str = DEFAULT_COMMIT_DELIMITER, churn_threshold: int = DEFAULT_CHURN_THRESHOLD, cochange_min_count: int = DEFAULT_COCHANGE_MIN_COUNT, max_files_per_commit: int = DEFAULT_MAX_FILES_PER_COMMIT) -> tuple[RawSignal, ...]`
   - **Fail-closed (`ValueError`)**:
     - `log_text` is not `str`
     - `path_scopes` is invalid
     - `commit_delimiter` is not a non-empty non-whitespace `str`
     - `churn_threshold` is not an `int` (excluding `bool`) or `< 1`
     - `cochange_min_count` is not an `int` (excluding `bool`) or `< 1`
     - `max_files_per_commit` is not an `int` (excluding `bool`) or `< 2`
   - If `log_text.strip() == ""` → return 1 fail-closed `RawSignal` (`subcategory="git.unknowns"`, `scope="core"`, `status="unknown"`, `source_ref="git:log"`, `data={"reason": "empty_git_log"}`).
   - Parses commit blocks delimited by lines whose stripped text equals `commit_delimiter`:
     - If no line matches `commit_delimiter` → return 1 fail-closed `RawSignal` (`subcategory="git.unknowns"`, `scope="core"`, `status="unknown"`, `source_ref="git:log"`, `data={"reason": "missing_commit_delimiter"}`).
     - Within each commit block:
       - The first non-empty line is treated as the commit hash if it matches `^[0-9a-fA-F]{7,40}$` (optional; if it does not match a hex hash, treat it as a file path so delimiter-only logs also work).
       - Remaining non-empty lines are file paths (strip whitespace, strip surrounding quotes, normalize `\` to `/`, deduplicate per commit).
       - Skip any path whose resolved scope is `"ignored"`.
   - **Churn Signals (`git.churn`)**:
     - Count how many commits touch each non-ignored file.
     - For every file with `commit_count >= churn_threshold`, sorted by `(-commit_count, path)`, emit 1 `RawSignal`:
       - `category="git"`, `subcategory="git.churn"`, `scope=resolved_scope`, `status="verified"`, `source_ref=path`, `join_keys=(path,)`, `data={"path": path, "commit_count": count, "total_commits": total_commits}`.
   - **Co-Change Signals (`git.cochange`)**:
     - For each commit, collect its unique `scope == "core"` files.
     - Only include commits where `2 <= len(core_files) <= max_files_per_commit` (skips single-file commits and mega-commits).
     - Count unordered pairs `(a, b)` with `a < b`.
     - For every pair with `cochange_count >= cochange_min_count`, sorted by `(-cochange_count, a, b)`, emit 1 `RawSignal`:
       - `category="git"`, `subcategory="git.cochange"`, `scope="core"`, `status="verified"`, `source_ref=f"{a} <-> {b}"`, `join_keys=(a, b)`, `data={"file_a": a, "file_b": b, "cochange_count": count, "jaccard": round(count / (churn[a] + churn[b] - count), 4)}`.
   - Returns `(*churn_signals, *cochange_signals)`.

- Keep EVERY function strictly at cyclomatic complexity `<= 10`.
