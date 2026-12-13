# Technical Design: `scope_policy_core` (v1.1)

## 1. Module Overview & Constraints
- **Module path**: `scope_policy_core.py`
- **Runtime**: Python 3.11+
- **Dependencies**: Standard library only (`dataclasses`, `fnmatch`). Zero file, network, or subprocess I/O.
- **Design goal**: Pure, deterministic, fail-closed repo-relative POSIX path normalization and 5-state scope classification. Every function MUST maintain AST McCabe cyclomatic complexity `<= 8`.

---

## 2. Public Constants & Data Types

```python
VALID_SCOPES: frozenset[str] = frozenset({
    "ignored",
    "core",
    "tests",
    "examples",
    "docs",
})

@dataclass(frozen=True, slots=True)
class ScopePolicy:
    custom_overrides: tuple[tuple[str, str], ...] = ()
    custom_ignores: tuple[str, ...] = ()
```

### Internal Constants
- `_DEFAULT_IGNORE_SEGMENTS: frozenset[str]`:
  `{".git", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".hypothesis", "node_modules", "target", "dist", "build", ".venv", "venv", ".tox", ".intake"}`
- `_EXAMPLE_SEGMENTS: frozenset[str]`:
  `{"examples", "example", "benchmarks", "benchmark", "samples"}`
- `_TEST_SEGMENTS: frozenset[str]`:
  `{"tests", "test"}`
- `_CONSTRAINT_RULE_FILES: frozenset[str]`:
  `{"AGENTS.md", "CLAUDE.md", "CONTRIBUTING.md", "SKILL.md"}`
- `_LICENSE_PREFIXES: tuple[str, ...]`:
  `("license", "notice")`

---

## 3. Public Function Signatures & Contracts

### 3.1 `normalize_repo_path(raw_path: str) -> str`
Normalizes a raw path into a canonical repo-relative POSIX path.

**Processing steps (in order)**:
1. Validate `isinstance(raw_path, str)` and `raw_path.strip() != ""`.
2. Replace all `\` with `/`.
3. Reject POSIX absolute paths (`path.startswith("/")`) and Windows drive prefixes (`_has_windows_drive_prefix(path)`).
4. Split on `/`:
   - If any raw segment equals `".."`, raise `ValueError` (path traversal).
   - Drop empty segments (`""`, which collapses consecutive `/` and strips trailing `/`) and single-dot segments (`"."`, which strips leading `./`, repeated `././`, and interior `/./`).
5. If no segments remain (e.g., `"."`, `"./"`, `"./."`), raise `ValueError`.
6. Return `"/".join(segments)`.

**Error contract (`ValueError`)**:
- Non-string input (e.g., `None`, `int`, `bytes`, `list`).
- Empty string `""` or whitespace-only string (e.g., `"   "`, `"\t\n"`).
- Leading `/` (including `\\` converted to `//`).
- Windows drive prefix (`^[A-Za-z]:`, e.g., `C:/a.py`, `D:\a.py`, `c:a.py`).
- Any segment equal to `".."` anywhere in the path.
- Normalized result is empty or `"."`.

### 3.2 `validate_policy(policy: ScopePolicy) -> None`
Validates a `ScopePolicy` instance before use.

**Error contract (`ValueError`)**:
- `policy` is not an instance of `ScopePolicy`.
- Any entry in `policy.custom_overrides` is not a 2-element `(pattern, scope)` pair of strings, or `pattern.strip() == ""`, or `scope not in VALID_SCOPES`.
- Any entry in `policy.custom_ignores` is not a `str` or `pattern.strip() == ""`.

### 3.3 `classify_path(raw_path: str, policy: ScopePolicy | None = None) -> str`
Validates inputs and classifies a path into one of `VALID_SCOPES`.

**Execution order (fail-closed, strict top-down, first match wins)**:
1. If `policy is not None`, call `validate_policy(policy)`.
2. Call `norm_path = normalize_repo_path(raw_path)` and split `segments = tuple(norm_path.split("/"))`.
3. **Layer 1 — `custom_overrides`** (if `policy is not None`): return `scope` for the first `(pattern, scope)` where `_glob_match(norm_path, pattern)` is `True`.
4. **Layer 2 — `custom_ignores`** (if `policy is not None`): return `"ignored"` if any `pattern` matches via `_glob_match(norm_path, pattern)`.
5. **Layer 3 — `default_ignore`**: return `"ignored"` if any segment in `segments` is in `_DEFAULT_IGNORE_SEGMENTS` (including `".hypothesis"` per v1.1 Addendum).
6. **Layer 4 — `default_scope`**: delegate to `_classify_default_scope(norm_path, segments)`.

---

## 4. `default_scope` Strict Top-Down Rules

Evaluated strictly in order 1 -> 6; first match wins:

1. **`examples`**: Any segment `s.lower() in _EXAMPLE_SEGMENTS`.
2. **`tests`**: Any segment `s.lower() in _TEST_SEGMENTS`, OR `_is_test_filename(segments[-1].lower())` where filename matches `test_*.py`, `*_test.py`, or `conftest.py`.
3. **`examples` (standalone fixtures)**: Any segment `s.lower() == "fixtures"`. (Because Rule 2 ran first, `tests/fixtures/*` already returned `"tests"`.)
4. **`core` (architecture spec exceptions, before general `docs`)**:
   - `norm_path == "structure_map.md"` (repo root only)
   - `_glob_match(norm_path, "units/**/*.md")`
   - `_glob_match(norm_path, "specs/**/*.md")`
   - `len(segments) == 2 and segments[0] == "docs"` and filename (case-insensitive) contains `"spec"` and ends with `".md"` (`docs/*spec*.md`)
   - `norm_path == "docs/harness-map.md"`
5. **`docs` (general documentation & licenses, excluding constraint rule files)**:
   - If `segments[-1] in _CONSTRAINT_RULE_FILES` (`AGENTS.md`, `CLAUDE.md`, `CONTRIBUTING.md`, `SKILL.md`), return `False` (falls through to Rule 6 `"core"`).
   - Otherwise match if any of:
     - `_glob_match(norm_path, "docs/**/*.md")`
     - Root-level `*.md`: `len(segments) == 1` and `segments[0].lower().endswith(".md")`
     - Root-level license/notice: `len(segments) == 1` and (`segments[0].lower().startswith(("license", "notice"))` or `segments[0].lower() == "commercial-license.md"`)
6. **`core` (catch-all fallback)**: Return `"core"` for all remaining paths.

---

## 5. POSIX Glob Matching Rules

Implemented purely on POSIX `/` segments (no `pathlib.Path.match` quirks, no exponential regex backtracking):

- **Pattern normalization (`_normalize_pattern`)**:
  - Replace `\` with `/`, split on `/`, drop empty `""` and `"."` segments.
- **Segment matching (`_match_glob_segments`)**:
  - Match `path_segs: tuple[str, ...]` against `pat_segs: tuple[str, ...]` using iterative dynamic programming or memoized indices `(pi, qi)` in `O(len(path_segs) * len(pat_segs))` time:
    - If `pat_segs[qi] == "**"`: matches **zero** path segments `(pi, qi + 1)` OR **one or more** path segments `(pi + 1, qi)` (when `pi < len(path_segs)`).
    - Otherwise: `pat_segs[qi]` matches **exactly one** path segment `path_segs[pi]` using `fnmatch.fnmatchcase(path_segs[pi], pat_segs[qi])`.
- **Key behavioral guarantees**:
  - `*` and `?` never cross `/` because matching is per-segment (`docs/*.md` matches `docs/a.md`, NOT `docs/sub/a.md`).
  - `**` crosses `/` and matches **zero** segments (`units/**/*.md` matches both `units/a.md` and `units/a/b.md`; `**/*.py` matches both `a.py` and `src/pkg/a.py`).
  - Consecutive `**` segments collapse cleanly without exponential blowup.
  - Custom glob patterns (`custom_overrides`, `custom_ignores`) are case-sensitive POSIX globs.

---

## 6. Helper Decomposition & Complexity Budget

Every function MUST remain strictly at AST McCabe `CC <= 8`:

| Function | Responsibility | Target CC |
|---|---|---|
| `_has_windows_drive_prefix(path: str) -> bool` | Detect `^[A-Za-z]:` drive prefix | 2 |
| `normalize_repo_path(raw_path: str) -> str` | Validate & canonicalize POSIX path | 6 |
| `validate_policy(policy: ScopePolicy) -> None` | Validate `ScopePolicy` structure & values | 6 |
| `_normalize_pattern(pattern: str) -> tuple[str, ...]` | Normalize glob pattern into segments | 2 |
| `_match_glob_segments(path_segs, pat_segs) -> bool` | `O(N*M)` POSIX segment matcher with `**` zero-segment support | 6 |
| `_glob_match(norm_path: str, pattern: str) -> bool` | Convenience wrapper over `_match_glob_segments` | 2 |
| `_match_custom_overrides(norm_path, overrides) -> str \| None` | First-match scan over `custom_overrides` | 3 |
| `_match_custom_ignores(norm_path, ignores) -> bool` | Any-match scan over `custom_ignores` | 2 |
| `_is_default_ignored(segments: tuple[str, ...]) -> bool` | Check `_DEFAULT_IGNORE_SEGMENTS` membership | 2 |
| `_is_test_filename(filename_lower: str) -> bool` | Check `test_*.py`, `*_test.py`, `conftest.py` | 3 |
| `_is_core_spec_exception(norm_path, segments) -> bool` | Rule 4 architecture spec exceptions | 6 |
| `_is_docs_file(norm_path, segments) -> bool` | Rule 5 docs & licenses minus constraint files | 6 |
| `_classify_default_scope(norm_path, segments) -> str` | Orchestrate Rules 1–6 top-down | 6 |
| `classify_path(raw_path, policy=None) -> str` | Orchestrate validation, normalization, and 4-layer precedence | 5 |
