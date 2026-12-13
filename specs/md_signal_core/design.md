# Technical Design: `md_signal_core`

## 1. Module Overview
- **File**: `md_signal_core.py`
- **Python**: 3.11+ (stdlib only: `dataclasses`, `re`). Zero file, network, or subprocess I/O.
- **Complexity Constraint**: Every function and helper MUST stay strictly at cyclomatic complexity `<= 10`.
- **Responsibility**: Pure Markdown raw-signal extractor for `arch_specs` (`scope == "core"`) and `docs` (`scope in {"tests", "examples", "docs"}`). Never assigns `fact_id` and never computes `sha256` hashes.

---

## 2. Public Constants & Data Model

```python
ALLOWED_SCOPES: frozenset[str] = frozenset({"core", "tests", "examples", "docs"})

EXCLUDED_CONSTRAINT_FILES: frozenset[str] = frozenset({
    "AGENTS.md",
    "CLAUDE.md",
    "CONTRIBUTING.md",
    "SKILL.md",
})

GAP_MARKERS: tuple[str, ...] = (
    "TODO",
    "FIXME",
    "TBD",
    "KNOWN GAP",
    "NOT SHOWN YET",
    "WIP",
)

MAX_SUMMARY_HEADINGS: int = 12
```

### `RawSignal`
Frozen dataclass with exact fields (no `fact_id`, no `fingerprint`):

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

- `category`: `"arch_specs"` when `scope == "core"`, otherwise `"docs"`.
- `status`: one of `"verified"`, `"conflict"`, `"gap"`.
- `source_ref`: normalized `rel_path` for file-level signals (`maps`, `pages`, `symbols`), or `f"{rel_path}:{line_no}"` (1-based line number) for line-level signals (`broken_links`, `open_gaps`).

---

## 3. Public Function Signatures & Exact Contracts

### 3.1 `resolve_relative_posix_link(source_rel_path: str, raw_target: str) -> str | None`
Resolves a raw Markdown link target relative to `source_rel_path` using a pure POSIX segment stack.

**Fail-closed (`ValueError`)**:
- `source_rel_path` is not a `str` or `source_rel_path.strip() == ""`.
- `raw_target` is not a `str`.

**Normalization & Filtering Rules**:
1. Strip surrounding whitespace from `raw_target`.
2. If the result starts with `<` and ends with `>`, strip the outer `<` and `>` and strip whitespace again.
3. If empty or starts with `#`, return `None`.
4. If the lowercased target starts with any of `("http://", "https://", "mailto:", "data:", "tel:")`, return `None`.
5. Strip `#anchor` (`split("#", 1)[0]`), then strip `?query` (`split("?", 1)[0]`), then strip whitespace.
6. If empty after stripping, return `None`.
7. Normalize backslashes `\` to `/`.
8. If target starts with `/` (repo-absolute or OS-absolute), return `""` (sentinel meaning `escapes_repo`).
9. Strip trailing `/` (`rstrip("/")`). If empty, return `""`.

**POSIX Segment Stack Resolution**:
1. Normalize `source_rel_path` by replacing `\` with `/`.
2. Compute `parent_parts = [p for p in norm_source.split("/")[:-1] if p and p != "."]`.
3. Iterate over `seg` in `target.split("/")`:
   - If `seg == ""` or `seg == "."`: skip.
   - If `seg == ".."`:
     - If `parent_parts` is empty: return `""` (escaped above repo root).
     - Pop last element of `parent_parts`.
   - Else: append `seg` to `parent_parts`.
4. If `parent_parts` is empty, return `""`; otherwise return `"/".join(parent_parts)`.

---

### 3.2 `extract_inline_code_symbols(line: str) -> tuple[str, ...]`
Extracts identifier/path-like tokens from inline backtick spans on a single line.

**Fail-closed (`ValueError`)**:
- `line` is not a `str`.

**Backtick Span Parsing Rules**:
- Scan left-to-right for runs of `n >= 1` consecutive backticks (`` ` ``).
- A run of `n` backticks opens a code span if and only if a later run of **exactly** `n` consecutive backticks (not preceded or followed by another backtick) exists on the same line.
- If no matching closing run exists, treat those `n` backticks as literal text and continue scanning after them.
- Otherwise, the raw span content is the exact substring between the opening and closing runs.

**Token Filtering Rules**:
Keep raw span content `token` if and only if ALL hold:
1. `2 <= len(token) <= 80`.
2. Matches full regex `^[A-Za-z_][A-Za-z0-9_./:-]*$` (which inherently rejects any whitespace or disallowed punctuation).
3. `not token.lower().startswith(("http://", "https://"))`.

Return matching tokens as a `tuple[str, ...]` in encounter order (duplicates preserved at line level; deduplication and sorting happen at file level).

---

### 3.3 `extract_markdown_signals(rel_path: str, scope: str, content: str, repo_path_index: frozenset[str] | set[str]) -> tuple[RawSignal, ...]`

**Fail-closed (`ValueError`)**:
Raise `ValueError` if ANY of the following hold:
1. `rel_path` is not a `str` or `rel_path.strip() == ""`.
2. After normalizing `\` to `/`: `rel_path` starts with `/`, ends with `/`, or contains `".."` as any `/`-separated path segment.
3. Filename (`norm_rel_path.rsplit("/", 1)[-1]`) is in `EXCLUDED_CONSTRAINT_FILES` (applies to both root paths like `"AGENTS.md"` and nested paths like `"sub/SKILL.md"`).
4. `scope` is not a `str` or `scope not in ALLOWED_SCOPES` (notably rejects `"ignored"`).
5. `content` is not a `str`.
6. `repo_path_index` is not a `set` or `frozenset` (`isinstance(repo_path_index, (set, frozenset))`), or any element in `repo_path_index` is not a `str`.

**Fenced Code Block Rules**:
- Maintain `active_fence: tuple[str, int] | None = None` (`(fence_char, fence_len)`).
- When `active_fence is None`:
  - Match `^[ ]{0,3}(`{3,}|~{3,})(.*)$`.
  - If matched with `(fence_str, info_str)`:
    - If `fence_str[0] == "`"` and `` "`" `` in `info_str`: NOT a fence opener (inline backtick span on a single line); process line normally.
    - Otherwise, enter fence: `active_fence = (fence_str[0], len(fence_str))`, and skip this line.
- When `active_fence is not None` with `(fence_char, fence_len)`:
  - If line matches `^[ ]{0,3}<fence_char>{fence_len,}[ \t]*$`: close fence (`active_fence = None`).
  - Either way, skip this line (do not extract headings, symbols, links, or gap markers).
- Unclosed fences at EOF simply skip all remaining lines.

**Per-Line Processing (Non-Fenced Lines, 1-based `line_no`)**:
1. **Inline-code symbol extraction FIRST**:
   - Parse inline code spans on the raw line using `_parse_inline_code(line) -> (spans, stripped_line)`.
   - Collect valid symbols from `spans` into file-level `seen_symbols: set[str]`.
   - In `stripped_line`, each closed inline-code span is replaced with a single space `" "` (preventing false positives for `` `[label](url)` `` and `` `TODO` `` while also preventing adjacent words from fusing across a removed span, e.g., ``TO`x`DO`` -> `"TO DO"`).
2. **Headings**:
   - Match ATX levels 1–3 on the raw non-fenced line: `^[ ]{0,3}(#{1,3})[ \t]+(.+?)(?:[ \t]+#+[ \t]*)?$`.
   - Strip surrounding whitespace from group 2.
   - Append to `headings` while `len(headings) < MAX_SUMMARY_HEADINGS` (12).
   - Level 4+ (`#### ...`) and `#hashtag` (no space) are ignored.
3. **Broken local links** (scanned on `stripped_line`):
   - Match non-image links with `(?<!!)\[([^\]]+)\]\(([^)]+)\)`. (Image links `![alt](url)` are ignored.)
   - For each `(label, raw_target)`:
     - `resolved = resolve_relative_posix_link(norm_rel_path, raw_target)`.
     - If `resolved is None`: ignore.
     - If `resolved == ""`: emit `<category>.broken_links` signal:
       - `status="conflict"`, `source_ref=f"{norm_rel_path}:{line_no}"`
       - `summary=f"Link target escapes repository root: {raw_target}"`
       - `join_keys=(norm_rel_path, raw_target)`
       - `raw_fingerprint_input=f"{category}.broken_links|{norm_rel_path}:{line_no}|{raw_target}|escapes_repo"`
       - `data={"label": label, "target": raw_target, "reason": "escapes_repo"}`
     - Else check existence in `repo_path_index`:
       - Exists iff `resolved in repo_path_index` OR `any(p.startswith(resolved + "/") for p in repo_path_index)` (supports directory links like `benchmarks/` while preventing prefix collisions such as `bench/` matching `benchmarks/run.py`).
       - If missing, emit `<category>.broken_links` signal:
         - `status="conflict"`, `source_ref=f"{norm_rel_path}:{line_no}"`
         - `summary=f"Broken local link target: {resolved}"`
         - `join_keys=(norm_rel_path, resolved)`
         - `raw_fingerprint_input=f"{category}.broken_links|{norm_rel_path}:{line_no}|{resolved}|missing_target"`
         - `data={"label": label, "target": raw_target, "resolved": resolved, "reason": "missing_target"}`
4. **Open gaps** (scanned on `stripped_line`):
   - Search with `\b(TODO|FIXME|TBD|KNOWN GAP|NOT SHOWN YET|WIP)\b` (`re.IGNORECASE`).
   - Emit at most 1 `<category>.open_gaps` signal per line (using the first/leftmost match, uppercased as `marker`):
     - `status="gap"`, `source_ref=f"{norm_rel_path}:{line_no}"`
     - `summary=f"Open gap ({marker}) at {norm_rel_path}:{line_no}"`
     - `join_keys=(norm_rel_path, marker)`
     - `raw_fingerprint_input=f"{category}.open_gaps|{norm_rel_path}:{line_no}|{marker}|{stripped_line.strip()}"`
     - `data={"marker": marker, "line": line_no, "text": stripped_line.strip()}`

**File-Level Signals & Deterministic Ordering**:
Return a `tuple[RawSignal, ...]` ordered as:
1. **Document summary signal** (always emitted, 1 per file):
   - `subcategory = "arch_specs.maps"` if `category == "arch_specs"` else `"docs.pages"`
   - `status="verified"`, `source_ref=norm_rel_path`
   - `line_count = len(content.splitlines())` (0 for `""`)
   - `summary=f"Markdown document {norm_rel_path} ({line_count} lines, {len(headings)} headings)"`
   - `join_keys=(norm_rel_path,)`
   - `raw_fingerprint_input=f"{subcategory}|{norm_rel_path}|{line_count}|" + "|".join(headings)`
   - `data={"lines": line_count, "headings": headings}`
2. **Line-level signals** in ascending `line_no` order (within a line: `broken_links` in match order, then `open_gaps`).
3. **Symbols signal** (emitted ONLY if `seen_symbols` is non-empty):
   - `sorted_symbols = sorted(seen_symbols)`
   - `subcategory=f"{category}.symbols"`, `status="verified"`, `source_ref=norm_rel_path`
   - `summary=f"Extracted {len(sorted_symbols)} inline-code symbol(s) from {norm_rel_path}"`
   - `join_keys=(norm_rel_path, *sorted_symbols)`
   - `raw_fingerprint_input=f"{category}.symbols|{norm_rel_path}|" + ",".join(sorted_symbols)`
   - `data={"symbols": sorted_symbols}`

---

## 4. Helper Decomposition (Cyclomatic Complexity <= 10)

Every function stays well below CC 10:

| Function | Role | Est. CC |
|---|---|---|
| `_validate_rel_path(rel_path)` | Validate non-empty `str`, normalize `\`, reject leading/trailing `/`, `..`, and `EXCLUDED_CONSTRAINT_FILES` | 6 |
| `_validate_inputs(rel_path, scope, content, repo_path_index)` | Delegate path check; validate `scope`, `content`, `repo_path_index` type and element types | 6 |
| `_normalize_link_target(raw_target)` | Strip whitespace/`<>`, filter empty/`#`/URI schemes, strip `#`/`?`, normalize `\`, detect leading `/` | 7 |
| `_resolve_posix_segments(parent_parts, target)` | Pure POSIX stack traversal for `.` and `..`; return `""` on root escape | 6 |
| `resolve_relative_posix_link(source_rel_path, raw_target)` | Validate args, call `_normalize_link_target` and `_resolve_posix_segments` | 5 |
| `_find_closing_backticks(line, start, count)` | Locate exact run of `count` backticks | 6 |
| `_parse_inline_code(line)` | Extract raw backtick spans and build space-replaced `stripped_line` | 6 |
| `_is_valid_symbol(token)` | Check length 2..80, regex fullmatch, exclude `http://`/`https://` | 4 |
| `extract_inline_code_symbols(line)` | Validate `line`, parse spans, filter with `_is_valid_symbol` | 3 |
| `_update_fence_state(line, active_fence)` | Open/close `` ``` `` or `~~~` fence and indicate whether line is skipped | 7 |
| `_extract_heading(line)` | Match ATX H1–H3 and strip trailing `#` | 2 |
| `_target_exists(resolved, repo_path_index)` | Exact file match or `resolved + "/"` directory prefix match | 3 |
| `_scan_line_links(rel_path, scope, category, line_no, stripped_line, repo_path_index)` | Scan links on one line and build `broken_links` signals | 5 |
| `_scan_line_gap(rel_path, scope, category, line_no, stripped_line)` | Scan first gap marker on one line and build `open_gaps` signal | 2 |
| `_build_summary_signal(rel_path, scope, category, line_count, headings)` | Construct `arch_specs.maps` or `docs.pages` signal | 2 |
| `_build_symbols_signal(rel_path, scope, category, symbols)` | Construct `<category>.symbols` signal if non-empty | 2 |
| `extract_markdown_signals(rel_path, scope, content, repo_path_index)` | Orchestrate validation, line loop, and final signal tuple assembly | 7 |
