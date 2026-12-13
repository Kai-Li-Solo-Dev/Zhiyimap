# Technical Design: `git_signal_core`

## 1. Module Overview & Constraints
- **Module path**: `git_signal_core.py`
- **Language**: Python 3.11+ (`from __future__ import annotations`)
- **Dependencies**: Python standard library only (`collections.Counter`, `dataclasses.dataclass`, `itertools.combinations`, `re`). Zero file/network/subprocess I/O, zero `hashlib`/`sha256`, zero `fact_id` generation.
- **Complexity budget**: Every function (public and private) MUST remain strictly at cyclomatic complexity `<= 10` (target `<= 8`) under the AST McCabe formula:
  `1 + count(If, For, AsyncFor, While, Try, ExceptHandler, With, AsyncWith, IfExp, Match) + sum(max(0, len(values) - 1) for BoolOp)`.

---

## 2. Exported Constants & Schema

### Constants
```python
ALLOWED_SCOPES: frozenset[str] = frozenset({"core", "tests", "examples", "docs"})
ALL_SCOPES: frozenset[str] = frozenset({"ignored", "core", "tests", "examples", "docs"})
DEFAULT_COMMIT_DELIMITER: str = "---COMMIT---"
DEFAULT_CHURN_THRESHOLD: int = 3
DEFAULT_COCHANGE_MIN_COUNT: int = 2
DEFAULT_MAX_FILES_PER_COMMIT: int = 20
```

### Internal Constants
```python
_ORDERED_SCOPES: tuple[str, ...] = ("core", "tests", "examples", "docs")
_HEX_HASH_RE: re.Pattern[str] = re.compile(r"^[0-9a-fA-F]{7,40}$")
```

### `RawSignal` Dataclass
Frozen 9-field dataclass (exact field order):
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
- `category` is always `"git"`.
- `subcategory` is one of `"git.working_tree"`, `"git.churn"`, `"git.cochange"`, `"git.unknowns"`.
- `scope` is always in `ALLOWED_SCOPES`.
- `status` is one of `"verified"`, `"gap"`, `"unknown"`.

---

## 3. Shared Validation & Normalization Contracts

### Path Normalization (`_normalize_path(raw: str) -> str`)
1. `text = raw.strip()`
2. If `len(text) >= 2 and text[0] == '"' and text[-1] == '"'`, strip one outer pair of double quotes: `text = text[1:-1]`.
3. Normalize Windows separators to POSIX: `text = text.replace("\\", "/")`.
4. Strip any leading `"./"` prefixes (`while text.startswith("./"): text = text[2:]`).
5. Return `text`.

### `path_scopes` Validation (`_validate_path_scopes(path_scopes: dict[str, str]) -> dict[str, str]`)
Fail-closed with `ValueError` if:
- `path_scopes` is not a `dict`.
- Any key is not a `str` or `key.strip() == ""` (or normalizes to `""`).
- Any value is not a `str` or `value not in ALL_SCOPES`.

Returns a new `dict[str, str]` mapping `_normalize_path(key)` to `value`.

### Scope Resolution (`_resolve_scope(path: str, normalized_scopes: dict[str, str]) -> str`)
- Return `normalized_scopes.get(path, "core")`.
- Any path whose resolved scope is `"ignored"` is excluded from working-tree counts, churn counts, and co-change pairs.

### Integer Threshold Validation (`_validate_int_min(value: object, name: str, minimum: int) -> int`)
Fail-closed with `ValueError` if:
- `isinstance(value, bool)` is `True` (booleans MUST be rejected even though `bool` subclasses `int`).
- `not isinstance(value, int)`.
- `value < minimum`.

---

## 4. Public Function 1: `parse_git_status_porcelain`

### Signature
```python
def parse_git_status_porcelain(
    status_text: str,
    path_scopes: dict[str, str],
) -> tuple[RawSignal, ...]:
```

### Fail-Closed Validation (`ValueError`)
- Raise `ValueError` if `not isinstance(status_text, str)`.
- Validate `path_scopes` via `_validate_path_scopes(path_scopes)`.

### Line Parsing & Malformed Line Contract
Iterate over `status_text.splitlines()`, skipping empty or whitespace-only lines (`not line.strip()`).

A non-empty line is structurally valid iff:
1. `len(line) >= 4` and `line[2] == " "`.
2. `xy = line[:2]` has at least one non-space character (`xy.strip() != ""`).
3. `raw_payload = line[3:]` is preserved **unstripped** and has non-empty stripped content (`raw_payload.strip() != ""`). Preserving `raw_payload` unstripped ensures malformed rename lines with trailing/leading whitespace next to the arrow (such as `"R  src/old.py -> "` or `"R   -> src/new.py"`) still match `" -> " in raw_payload` rather than losing the space before splitting.
4. After classification/normalization:
   - For rename/copy (`("R" in xy or "C" in xy)` and `" -> "` in `raw_payload`): split `raw_payload` once on `" -> "` **before** stripping, then normalize each side with `_normalize_path`. Both normalized paths `(old_path, new_path)` MUST be non-empty (if either side normalizes to `""`, emit `malformed_status_line`).
   - For all other entries: `_normalize_path(raw_payload)` is non-empty.

Any non-empty line failing any of the above emits 1 fail-closed `unknown` `RawSignal` (in input line order):
- `category="git"`
- `subcategory="git.unknowns"`
- `scope="core"`
- `status="unknown"`
- `source_ref="git:status"`
- `summary=f"Malformed git status porcelain line: {line}"`
- `join_keys=("git:status",)`
- `raw_fingerprint_input=f"git:unknown:malformed_status_line:{line}"`
- `data={"reason": "malformed_status_line", "line": line}`

### Classification Priority & Scope Filtering
For each valid `(xy, raw_payload)`, classify in this exact order:
1. **`untracked`**: `xy == "??"` → `path = _normalize_path(raw_payload)`; scope checked on `path`.
2. **`renamed`**: `("R" in xy or "C" in xy)` and `" -> "` in `raw_payload` → split unstripped `raw_payload` once on `" -> "` into `(old_raw, new_raw)`, normalize each side via `_normalize_path` into `(old_path, new_path)` (malformed if either is empty); scope checked on destination `new_path`; stored as `(old_path, new_path)`.
3. **`deleted`**: `"D" in xy` (and not classified as `renamed`) → `path = _normalize_path(raw_payload)`; scope checked on `path`.
4. **`modified`**: all other valid status codes (e.g., `M`, `A`, `U`, `T`, or `R`/`C` without `" -> "`) → `path = _normalize_path(raw_payload)`; scope checked on `path`.

If the resolved scope is `"ignored"`, exclude the entry completely.

### Deduplication, Sorting, and `git.working_tree` Signal
- `modified`: sorted unique `list[str]`
- `untracked`: sorted unique `list[str]`
- `deleted`: sorted unique `list[str]`
- `renamed`: sorted unique `list[dict[str, str]]` sorted by `(old_path, new_path)`, formatted as `{"from": old_path, "to": new_path}`.
- `total_dirty = len(modified) + len(untracked) + len(deleted) + len(renamed)`
- `is_clean = total_dirty == 0`
- `by_scope`: deterministic `dict[str, int]` containing all 4 keys in fixed order `("core", "tests", "examples", "docs")`, counting each deduplicated entry in `modified`, `untracked`, `deleted` (by its resolved scope) and `renamed` (by destination `item["to"]` resolved scope). Note: `sum(by_scope.values()) == total_dirty`.

Always emit 1 `git.working_tree` `RawSignal`:
- `category="git"`
- `subcategory="git.working_tree"`
- `scope="core"`
- `status="verified"` if `is_clean` else `"gap"`
- `source_ref="git:status"`
- `summary`:
  - If `is_clean`: `"Working tree is clean"`
  - Otherwise: `f"Working tree has {total_dirty} dirty entries ({len(modified)} modified, {len(untracked)} untracked, {len(deleted)} deleted, {len(renamed)} renamed)"`
- `join_keys=("git:status",)`
- `raw_fingerprint_input=f"git:working_tree:clean={is_clean}:total={total_dirty}:m={len(modified)}:u={len(untracked)}:d={len(deleted)}:r={len(renamed)}"`
- `data`:
  ```python
  {
      "is_clean": is_clean,
      "total_dirty": total_dirty,
      "modified": modified,
      "untracked": untracked,
      "deleted": deleted,
      "renamed": renamed,
      "by_scope": by_scope,
  }
  ```

### Return Order
Return `(working_tree_signal, *unknown_signals)`.

---

## 5. Public Function 2: `parse_git_log_name_only`

### Signature
```python
def parse_git_log_name_only(
    log_text: str,
    path_scopes: dict[str, str],
    *,
    commit_delimiter: str = DEFAULT_COMMIT_DELIMITER,
    churn_threshold: int = DEFAULT_CHURN_THRESHOLD,
    cochange_min_count: int = DEFAULT_COCHANGE_MIN_COUNT,
    max_files_per_commit: int = DEFAULT_MAX_FILES_PER_COMMIT,
) -> tuple[RawSignal, ...]:
```

### Fail-Closed Validation (`ValueError`)
Raise `ValueError` if any of the following hold:
- `not isinstance(log_text, str)`
- `path_scopes` fails `_validate_path_scopes`
- `not isinstance(commit_delimiter, str)` or `commit_delimiter.strip() == ""`
- `churn_threshold` fails `_validate_int_min(churn_threshold, "churn_threshold", 1)` (rejects `bool` and `< 1`)
- `cochange_min_count` fails `_validate_int_min(cochange_min_count, "cochange_min_count", 1)` (rejects `bool` and `< 1`)
- `max_files_per_commit` fails `_validate_int_min(max_files_per_commit, "max_files_per_commit", 2)` (rejects `bool` and `< 2`)

### Fail-Closed `unknown` Outcomes
1. **Empty log** (`log_text.strip() == ""`):
   Return 1-element tuple with:
   - `category="git"`, `subcategory="git.unknowns"`, `scope="core"`, `status="unknown"`, `source_ref="git:log"`
   - `summary="Git log output is empty"`
   - `join_keys=("git:log",)`
   - `raw_fingerprint_input="git:unknown:empty_git_log"`
   - `data={"reason": "empty_git_log"}`
2. **Missing commit delimiter** (no line has `line.strip() == commit_delimiter.strip()`):
   Let `delimiter = commit_delimiter.strip()`.
   Return 1-element tuple with:
   - `category="git"`, `subcategory="git.unknowns"`, `scope="core"`, `status="unknown"`, `source_ref="git:log"`
   - `summary=f"Git log output is missing commit delimiter '{delimiter}'"`
   - `join_keys=("git:log",)`
   - `raw_fingerprint_input=f"git:unknown:missing_commit_delimiter:{delimiter}"`
   - `data={"reason": "missing_commit_delimiter"}`

### Commit Block Parsing
- Let `delimiter = commit_delimiter.strip()`.
- Scan `log_text.splitlines()`. Each line with `line.strip() == delimiter` starts a new commit block. Lines before the first delimiter are ignored.
- `total_commits = len(blocks)` (every delimited block counts as 1 commit, even if it has zero non-ignored files).
- Within each block:
  1. Collect non-empty stripped lines: `non_empty = [ln.strip() for ln in block_lines if ln.strip()]`.
  2. If `non_empty` is empty, commit has `frozenset()` files.
  3. If `_HEX_HASH_RE.match(non_empty[0])`, treat `non_empty[0]` as the optional commit hash and parse `non_empty[1:]` as file paths; otherwise treat all of `non_empty` as file paths.
  4. For each file line: normalize via `_normalize_path(raw)`. Skip if empty or if `_resolve_scope(path, normalized_scopes) == "ignored"`.
  5. Deduplicate per commit into a `frozenset[str]`.

### Churn Signals (`git.churn`)
- Count how many commits touch each non-ignored file (`churn_counts: Counter[str]`).
- Select all `(path, count)` with `count >= churn_threshold`, sorted by `(-count, path)`.
- For each qualifying file:
  - `category="git"`
  - `subcategory="git.churn"`
  - `scope=_resolve_scope(path, normalized_scopes)`
  - `status="verified"`
  - `source_ref=path`
  - `summary=f"{path} changed in {count}/{total_commits} commits"`
  - `join_keys=(path,)`
  - `raw_fingerprint_input=f"git:churn:{path}:{count}:{total_commits}"`
  - `data={"path": path, "commit_count": count, "total_commits": total_commits}`

### Co-Change Signals (`git.cochange`)
- For each commit's file set:
  1. Collect sorted unique files with `_resolve_scope(path, normalized_scopes) == "core"`: `core_files`.
  2. Include this commit iff `2 <= len(core_files) <= max_files_per_commit` (skips single-file commits and mega-commits).
  3. For each pair `(file_a, file_b)` in `itertools.combinations(core_files, 2)` (guaranteed `file_a < file_b`), increment `pair_counts[(file_a, file_b)]`.
- Select all `((file_a, file_b), count)` with `count >= cochange_min_count`, sorted by `(-count, file_a, file_b)`.
- For each qualifying pair:
  - `union_count = churn_counts[file_a] + churn_counts[file_b] - count`
  - `jaccard = round(count / union_count, 4)`
  - `category="git"`
  - `subcategory="git.cochange"`
  - `scope="core"`
  - `status="verified"`
  - `source_ref=f"{file_a} <-> {file_b}"`
  - `summary=f"{file_a} and {file_b} co-changed in {count} commits (Jaccard {jaccard:.4f})"`
  - `join_keys=(file_a, file_b)`
  - `raw_fingerprint_input=f"git:cochange:{file_a}:{file_b}:{count}:{jaccard:.4f}"`
  - `data={"file_a": file_a, "file_b": file_b, "cochange_count": count, "jaccard": jaccard}`

### Return Order
Return `(*churn_signals, *cochange_signals)`. If the log is valid (non-empty and contains at least one delimiter) but no file meets `churn_threshold` and no pair meets `cochange_min_count`, return `()`.

---

## 6. Helper Decomposition & Cyclomatic Complexity Budget

Every function stays strictly at `CC <= 7` (comfortably below the `<= 10` gate):

| Function | Responsibility | Estimated CC |
|---|---|---|
| `_normalize_path(raw: str) -> str` | Strip whitespace, outer `"..."`, `\` -> `/`, leading `./` | 5 |
| `_validate_scope_entry(key: object, value: object) -> tuple[str, str]` | Validate one `path_scopes` key/value pair and normalize key | 6 |
| `_validate_path_scopes(path_scopes: dict[str, str]) -> dict[str, str]` | Validate `dict` type and build normalized scope map | 3 |
| `_validate_int_min(value: object, name: str, minimum: int) -> int` | Reject `bool`, non-`int`, and values `< minimum` | 4 |
| `_resolve_scope(path: str, normalized_scopes: dict[str, str]) -> str` | Lookup scope with `"core"` default | 1 |
| `_make_unknown_signal(...) -> RawSignal` | Construct a `git.unknowns` `RawSignal` | 2 |
| `_parse_porcelain_line(line: str) -> tuple[str, str] | None` | Check length `>= 4`, `line[2] == " "`, non-blank `xy` & `raw_payload.strip() != ""`; return `(xy, line[3:])` unstripped | 5 |
| `_parse_rename_payload(raw_payload: str) -> tuple[str, str] | None` | Split unstripped `raw_payload` on `" -> "` once and validate both `_normalize_path` sides non-empty | 3 |
| `_classify_porcelain_entry(xy: str, raw_payload: str) -> tuple[str, str | tuple[str, str]] | None` | Check `" -> " in raw_payload` before stripping; map `(xy, raw_payload)` to `untracked`/`renamed`/`deleted`/`modified` or `None` | 7 |
| `_record_porcelain_entry(classified, normalized_scopes, buckets) -> None` | Filter `"ignored"` scope and insert into deduplicated bucket set | 4 |
| `_count_by_scope(modified, untracked, deleted, renamed, normalized_scopes) -> dict[str, int]` | Tally deduplicated dirty entries across `_ORDERED_SCOPES` | 2 |
| `_build_working_tree_signal(buckets, normalized_scopes) -> RawSignal` | Sort buckets and assemble `git.working_tree` `RawSignal` | 3 |
| `parse_git_status_porcelain(status_text, path_scopes) -> tuple[RawSignal, ...]` | Validate inputs, parse lines, return `(working_tree, *unknowns)` | 6 |
| `_split_commit_blocks(log_text: str, delimiter: str) -> list[list[str]]` | Split lines into delimiter-started commit blocks | 4 |
| `_parse_commit_block(block_lines: list[str], normalized_scopes: dict[str, str]) -> frozenset[str]` | Skip optional hex hash, normalize/filter paths, deduplicate | 6 |
| `_build_churn_signals(churn_counts, total_commits, churn_threshold, normalized_scopes) -> list[RawSignal]` | Filter, sort `(-count, path)`, emit `git.churn` signals | 2 |
| `_collect_cochange_counts(commit_file_sets, normalized_scopes, max_files_per_commit) -> Counter[tuple[str, str]]` | Isolate `"core"` files, enforce `[2, max_files_per_commit]`, count pairs | 4 |
| `_build_cochange_signals(pair_counts, churn_counts, cochange_min_count) -> list[RawSignal]` | Filter, sort `(-count, a, b)`, compute Jaccard, emit `git.cochange` signals | 2 |
| `parse_git_log_name_only(...) -> tuple[RawSignal, ...]` | Validate inputs, handle empty/missing delimiter, aggregate & return signals | 7 |
