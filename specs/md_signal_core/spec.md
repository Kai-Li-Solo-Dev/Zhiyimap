# Unit 2 Spec: `md_signal_core`

- **Language**: Python 3.11+
- **Dependencies**: None (stdlib only, zero file/network/subprocess I/O)
- **Role in Architecture**: Pure Markdown raw-signal extractor serving both `arch_specs` and `docs` categories by consuming Unit 1's `scope` directly (no internal path-to-scope rules).

## Constants & Valid Inputs
- `ALLOWED_SCOPES = frozenset({"core", "tests", "examples", "docs"})` (note: `"ignored"` is rejected).
- `EXCLUDED_CONSTRAINT_FILES = frozenset({"AGENTS.md", "CLAUDE.md", "CONTRIBUTING.md", "SKILL.md"})` (these belong exclusively to Unit 7 `constraints`).
- `GAP_MARKERS`: case-insensitive whole-word markers `TODO`, `FIXME`, `TBD`, `KNOWN GAP`, `NOT SHOWN YET`, `WIP`.

## Output Contract: `RawSignal` (frozen dataclass or dict-convertible)
Units 2–7 emit **raw signals** only (never assign `fact_id`, never compute `sha256` fingerprints—`reconcile_core` owns both):
- `category: str` — `"arch_specs"` if `scope == "core"`, else `"docs"`.
- `subcategory: str` — one of:
  - `<category>.maps` (when `arch_specs`) or `<category>.pages` (when `docs`) — 1 document summary signal per file (`status="verified"`).
  - `<category>.broken_links` — 1 signal per broken local link (`status="conflict"`).
  - `<category>.open_gaps` — 1 signal per gap marker occurrence (`status="gap"`).
  - `<category>.symbols` — 1 signal per file (only emitted if at least 1 symbol is extracted) listing deduplicated sorted inline-code symbols for `spec × interface` matching (`status="verified"`).
- `scope: str` — passed-through `scope` from Unit 1.
- `status: str` — `"verified"` | `"conflict"` | `"gap"`.
- `source_ref: str` — `rel_path` (for file-level signals) or `f"{rel_path}:{line_no}"` (for line-level signals).
- `summary: str` — concise human-readable description.
- `join_keys: tuple[str, ...]` — deterministic keys for downstream reconciliation (e.g. `(rel_path,)` or `(rel_path, target)` or extracted symbols).
- `raw_fingerprint_input: str` — deterministic raw string for `reconcile_core` to hash.
- `data: dict[str, object]` — structured payload.

## Required Pure Functions
1. `resolve_relative_posix_link(source_rel_path: str, raw_target: str) -> str | None`
   - Strip `#anchor` and `?query` and surrounding whitespace/angle brackets.
   - Return `None` if target is empty, pure anchor (`#...`), or has a URI scheme (`http://`, `https://`, `mailto:`, `data:`, `tel:`).
   - Resolve relative to `source_rel_path`'s parent directory using pure POSIX segment stack (normalize `\` to `/`, handle `.` and `..`, strip trailing `/`).
   - If `..` escapes above repo root or target starts with `/` (repo-absolute or OS-absolute), return `""` (sentinel meaning unresolvable/escaped, which caller treats as broken with `reason="escapes_repo"`).
   - Otherwise return normalized repo-relative POSIX path string.

2. `extract_inline_code_symbols(line: str) -> tuple[str, ...]`
   - Extract content inside backtick spans (supporting single or multi-backtick spans like `` `foo` `` or ```` ``foo`` ````).
   - Keep only identifier/path-like tokens suitable for `spec × interface` matching:
     - No whitespace inside the span, length 2..80.
     - Matches `[A-Za-z_][A-Za-z0-9_./:-]*` (e.g. `reconcile_core`, `ScopePolicy`, `zhiyi/cli/main.py`, `scope_policy_core.classify_path`).
     - Exclude pure URLs (`http://`, `https://`).
   - Return tokens in encounter order (deduplication/sorting happens at file level).

3. `extract_markdown_signals(rel_path: str, scope: str, content: str, repo_path_index: frozenset[str] | set[str]) -> tuple[RawSignal, ...]`
   - **Fail-closed (`ValueError`)**:
     - `rel_path` is not a non-empty `str`, starts with `/`, or contains `..` segment.
     - `scope` not in `ALLOWED_SCOPES`.
     - Filename (last segment of `rel_path`) is in `EXCLUDED_CONSTRAINT_FILES`.
     - `content` is not a `str`.
     - `repo_path_index` is not a `set` or `frozenset` (or contains non-`str` entries).
   - **Fenced code handling**:
     - Track fenced code blocks opened by ` ``` ` or `~~~` (3+ identical fence chars, optionally indented up to 3 spaces) and closed by a line with at least the same number of the same fence char.
     - Skip all lines inside fenced code blocks for headings, links, gap markers, and inline-code symbol extraction.
   - **Inline code handling**:
     - Extract inline-code symbols FIRST from each non-fenced line.
     - Strip all inline-code spans BEFORE scanning for Markdown links and gap markers (prevents false positives like `` `[label](url)` `` or `` `TODO` ``).
   - **Headings**:
     - Extract ATX headings (`#`, `##`, `###`) outside fenced blocks (strip trailing `#` if any), cap at first 12 in document summary `data["headings"]`.
   - **Broken local links**:
     - Match non-image Markdown links `(?<!!)\[([^\]]+)\]\(([^)]+)\)` on inline-code-stripped lines.
     - Ignore targets where `resolve_relative_posix_link` returns `None`.
     - If resolved is `""` → emit `broken_links` signal (`status="conflict"`, `data={"label": ..., "target": ..., "reason": "escapes_repo"}`).
     - Else target exists iff `resolved in repo_path_index` OR any entry in `repo_path_index` starts with `resolved + "/"` (directory link support like `benchmarks/`).
     - If missing → emit `broken_links` signal (`status="conflict"`, `data={"label": ..., "target": ..., "resolved": resolved, "reason": "missing_target"}`).
   - **Open gaps**:
     - On inline-code-stripped lines, find `GAP_MARKERS` (case-insensitive whole-word); emit 1 `open_gaps` signal per matching line (first matched marker on that line).
   - **Symbols signal**:
     - If any unique inline-code symbols were extracted across the file, emit 1 `<category>.symbols` signal with `data={"symbols": sorted_unique_symbols}` and `join_keys=(rel_path, *sorted_unique_symbols)`.
   - **Document summary signal**:
     - Always emit 1 `<category>.maps` (if `arch_specs`) or `<category>.pages` (if `docs`) signal with `data={"lines": line_count, "headings": headings_list}`.
   - Keep every function strictly at cyclomatic complexity `<= 10`.
