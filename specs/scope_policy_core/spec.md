# Unit 1 Spec: `scope_policy_core`

- **Language**: Python 3.11+
- **Dependencies**: None (stdlib only, zero file/network/subprocess I/O)
- **Role in Architecture**: Single source of truth for repo-relative POSIX path normalization and 5-state scope classification across all 9 intake collectors.

## Valid Scope Enum
`VALID_SCOPES = frozenset({"ignored", "core", "tests", "examples", "docs"})`

## Inputs
1. `raw_path: str` — path string to normalize and classify.
2. `policy: ScopePolicy | None` — pre-parsed pure rule structure (no file I/O):
   - `custom_overrides: tuple[tuple[str, str], ...]` — ordered `(glob_pattern, scope)` pairs.
   - `custom_ignores: tuple[str, ...]` — ordered glob patterns to classify as `"ignored"`.

## Required Pure Functions
1. `normalize_repo_path(raw_path: str) -> str`
   - Convert `\` to `/`, strip leading `./` (repeatedly if `././`), collapse consecutive `/`, strip trailing `/`.
   - **Fail-closed (`ValueError`)**:
     - Non-string, empty string, or whitespace-only string.
     - Leading `/` (POSIX absolute path) or Windows drive prefix (e.g. `C:/`, `D:\`).
     - Any path segment equal to `..` (path traversal).
     - Result after normalization is empty or `.` (e.g. `"."`, `"./"`, `"./."`).
   - Also drop interior `.` segments (e.g. `"a/./b.py"` -> `"a/b.py"`).

2. `validate_policy(policy: ScopePolicy) -> None`
   - **Fail-closed (`ValueError`)**:
     - Any `custom_overrides` entry with empty/whitespace-only pattern or scope not in `VALID_SCOPES`.
     - Any `custom_ignores` entry with empty/whitespace-only pattern.

3. `classify_path(raw_path: str, policy: ScopePolicy | None = None) -> str`
   - Validate `policy` (if provided) and normalize `raw_path` first (fail-closed `ValueError`).
   - Outer precedence (strict top-down, first match wins):
     1. `custom_overrides`: first matching `(pattern, scope)` returns `scope`.
     2. `custom_ignores`: any matching pattern returns `"ignored"`.
     3. `default_ignore`: any path segment in `{".git", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", "node_modules", "target", "dist", "build", ".venv", "venv", ".tox", ".intake"}` returns `"ignored"`.
     4. `default_scope`: strict top-down rules below.

## `default_scope` Strict Top-Down Rules (first match wins)
1. **`examples`**: any segment in `{"examples", "example", "benchmarks", "benchmark", "samples"}` (case-insensitive).
2. **`tests`**: any segment in `{"tests", "test"}` (case-insensitive), OR filename matches `test_*.py`, `*_test.py`, or `conftest.py` (case-insensitive).
3. **`examples` (standalone fixtures)**: any segment equal to `"fixtures"` (case-insensitive; because rule 2 ran first, `tests/fixtures/*` already matched `"tests"`).
4. **`core` (architecture spec exceptions, before general `docs`)**:
   - `structure_map.md` (at repo root)
   - `units/**/*.md`
   - `specs/**/*.md`
   - `docs/*spec*.md` (case-insensitive filename containing `spec` ending in `.md` under `docs/`)
   - `docs/harness-map.md`
5. **`docs` (general documentation & licenses, excluding constraint rule files)**:
   - Exclude constraint rule filenames (case-sensitive or standard): `AGENTS.md`, `CLAUDE.md`, `CONTRIBUTING.md`, `SKILL.md` (these fall through to rule 6 `core`).
   - Match: any `docs/**/*.md`, any root-level `*.md`, or root-level `LICENSE*`, `NOTICE*`, `COMMERCIAL-LICENSE.md` (case-insensitive).
6. **`core` (catch-all fallback)**: everything else (source code, `pyproject.toml`, `Cargo.toml`, `Dockerfile*`, `.env*`, `.github/workflows/*`, constraint rule files, `Makefile`, `scripts/*`).

## Pattern Matching Semantics
- Glob patterns use POSIX `/` semantics (`*` matches within a single segment, `**` crosses `/` including zero segments like `units/**/*.md` matching `units/a.md` and `units/a/b.md`).
- Keep every function small and focused (target cyclomatic complexity ≤ 10).

## v1.1 Addendum: Additional Cache Ignore Segment
- Add `".hypothesis"` to the default ignored directory segments (alongside `".git"`, `".venv"`, `"__pycache__"`, `".pytest_cache"`, etc.) so Hypothesis property-test cache files anywhere in the repo classify as `"ignored"`.
