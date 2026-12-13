# Technical Design: `build_ci_core` (v2.0)

## 1. Module Constraints & Dependencies
- **Target file**: `build_ci_core.py`
- **Python version**: 3.11+
- **Allowed imports**: stdlib only (`dataclasses`, `re`, `tomllib`).
- **Prohibitions**:
  - Zero file, network, or subprocess I/O.
  - Zero `hashlib` / `sha256` hashing and zero `fact_id` generation.
  - Every function and helper MUST have AST McCabe cyclomatic complexity `<= 8` (counting `+1` base, `+1` per `If`/`For`/`AsyncFor`/`While`/`Try`/`ExceptHandler`/`With`/`AsyncWith`/`IfExp`/`Match`, `+1` per comprehension `for` generator and `if` filter, and `+max(0, len(values) - 1)` per `BoolOp`).

## 2. Public Constants & Data Contract

```python
from dataclasses import dataclass

ALLOWED_SCOPES: frozenset[str] = frozenset({"core", "tests", "examples", "docs"})
KNOWN_CI_TOOLS: tuple[str, ...] = (
    "pytest",
    "ruff",
    "mypy",
    "flake8",
    "unittest",
    "cargo test",
    "zhiyi verify",
)
```

Internal constants:
- `_CATEGORY = "build_ci"`
- `_PYTHON_DECLARED_CI_TOOLS: frozenset[str] = frozenset({"pytest", "ruff", "mypy", "flake8"})`
- `_PYTHON_CI_TEST_TOOLS: frozenset[str] = frozenset({"pytest", "unittest", "zhiyi verify"})`

### `RawSignal`
Frozen 9-field dataclass (exact field order, no extra fields):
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
Field invariants across all returned signals:
- `category`: always `"build_ci"`.
- `subcategory`: one of `"build_ci.dependencies"`, `"build_ci.workflows"`, `"build_ci.drift"`, `"build_ci.unknowns"`.
- `status`: `"verified"`, `"gap"`, or `"unknown"`.
- `summary`: non-empty human-readable description.
- `join_keys`: non-empty `tuple[str, ...]` starting with `source_ref`.
- `raw_fingerprint_input`: non-empty deterministic plain string (no hashing) uniquely summarizing the signal identity.

## 3. Fail-Closed Input Validation (`ValueError`) & Shared Helpers

### `_has_invalid_segments(rel_path: str) -> bool` (CC <= 3)
Split `rel_path` on `"/"` and return `True` if any segment `seg in ("", "..")` (which rejects leading `/`, trailing `/`, empty segments like `a//b`, and `..` traversal segments such as `../pyproject.toml` or `a/../b.toml`).

### `_validate_rel_path(rel_path: str) -> None` (CC <= 6)
Raise `ValueError` if any of the following holds:
1. `not isinstance(rel_path, str)`
2. `not rel_path.strip() or rel_path != rel_path.strip()` (empty, whitespace-only, or leading/trailing whitespace)
3. `"\\" in rel_path or _has_invalid_segments(rel_path)` (backslash, leading/trailing `/`, `//`, or `..` segment)

### `_validate_inputs(rel_path: str, scope: str, content: str) -> None` (CC <= 4)
1. Call `_validate_rel_path(rel_path)`.
2. If `not isinstance(scope, str) or scope not in ALLOWED_SCOPES`: raise `ValueError` (explicitly rejecting `"ignored"`, `""`, etc.).
3. If `not isinstance(content, str)`: raise `ValueError`.

### `_validate_signal_tuple(signals: object, arg_name: str) -> None` (CC <= 4)
1. If `not isinstance(signals, tuple)`: raise `ValueError` (rejects `list`, `set`, `None`, etc.).
2. If any element is not `isinstance(item, RawSignal)`: raise `ValueError`.

### `_normalize_pkg_name(dep_spec: str) -> str` (CC <= 2)
Shared PEP 503 package-name normalizer used by both `parse_pyproject_toml` (for PEP 735 `[dependency-groups]`) and `detect_manifest_ci_drift`:
1. Strip leading/trailing whitespace.
2. Strip environment marker after `;` (`spec.split(";", 1)[0]`).
3. Strip direct URL after `@` (`spec.split("@", 1)[0]`).
4. Extract leading distribution name before `[`, whitespace, or version operators `<`, `>`, `=`, `!`, `~`: `re.split(r"[\[\s<>=!~]", base, maxsplit=1)[0]`.
5. Apply PEP 503 normalization: `re.sub(r"[-_.]+", "-", name).lower()`.
6. Return `""` if empty.

## 4. Public Functions & Helper Decomposition

Every function and helper below is decomposed to stay strictly at AST McCabe `CC <= 7` (well below the `<= 8` ceiling).

### 4.1 `parse_pyproject_toml(rel_path: str, scope: str, content: str) -> tuple[RawSignal, ...]` (CC <= 6)
1. Validate inputs via `_validate_inputs(rel_path, scope, content)`.
2. Parse via `tomllib.loads(content)`.
   - On `tomllib.TOMLDecodeError as exc`: return a 1-tuple containing a `RawSignal`:
     - `category="build_ci"`, `subcategory="build_ci.unknowns"`, `scope=scope`, `status="unknown"`, `source_ref=rel_path`
     - `join_keys=(rel_path,)`
     - `raw_fingerprint_input=f"build_ci.unknowns|{scope}|{rel_path}|invalid_toml"`
     - `data={"reason": "invalid_toml", "error": str(exc)}`
3. Extract `[project]` table (`parsed.get("project")`; default `{}` if missing or not a `dict`).
4. Extract fields via focused helpers:
   - `name`: `project.get("name")` if `isinstance(..., str)` else `""`.
   - Helper `_extract_str_list(table: dict[str, object], key: str) -> list[str]` (CC <= 4):
     - Reads `table.get(key)`. If `isinstance(raw, list)`, returns `[item for item in raw if isinstance(item, str)]`, else `[]`.
     - Used for `dependencies = _extract_str_list(project, "dependencies")`.
   - Helper `_extract_pyproject_optional_deps(project: dict[str, object]) -> tuple[list[str], list[str]]` (CC <= 5):
     - Reads `project.get("optional-dependencies")` (the hyphenated PEP 621 key).
     - If `isinstance(raw_opt, dict)`:
       - `optional_groups = sorted(k for k in raw_opt.keys() if isinstance(k, str))`
       - `optional_dependencies`: flattened `list[str]` iterating `group` in `optional_groups`, extending via `_extract_str_list(raw_opt, group)`.
     - Else: returns `([], [])`.
   - Helper `_extract_group_pkg_names(entries: object) -> list[str]` (CC <= 5):
     - If `not isinstance(entries, list)`: returns `[]`.
     - Iterates `item` in `entries`: ignores any non-string entry (such as PEP 735 `{include-group = "..."}` dicts, ints, bools, etc.).
     - For each `str` entry, computes `pkg = _normalize_pkg_name(item)`; appends `pkg` when non-empty.
     - Returns the collected `list[str]`.
   - Helper `_extract_dependency_groups(parsed: dict[str, object]) -> list[str]` (CC <= 5):
     - Reads top-level PEP 735 `parsed.get("dependency-groups")`.
     - If `not isinstance(raw_groups, dict)`: returns `[]`.
     - Iterates `group` in `sorted(k for k in raw_groups.keys() if isinstance(k, str))`.
     - Extends result list with `_extract_group_pkg_names(raw_groups[group])`.
     - Returns the flattened `list[str]` of normalized package names.
   - Combine declared optional/group dependencies:
     - `all_opt_deps = all_opt_deps + _extract_dependency_groups(parsed)`
     - Preserves `[project].dependencies` in `data["dependencies"]`, `[project.optional-dependencies]` group names in `data["optional_groups"]`, and appends PEP 735 `[dependency-groups]` normalized package names (in sorted group-key order) to `data["optional_dependencies"]`.
     - When `[dependency-groups]` is absent or not a dict, `data` is byte-for-byte identical to v1.0 (exact 7-key schema).
   - Helper `_extract_pyproject_scripts(project: dict[str, object]) -> dict[str, str]` (CC <= 5):
     - Reads `project.get("scripts")`.
     - If `isinstance(raw_scripts, dict)`, returns `{k: v for k, v in raw_scripts.items() if isinstance(k, str) and isinstance(v, str)}`; else `{}`.
   - Helper `_extract_cli_module_map(scripts: dict[str, str]) -> dict[str, str]` (CC <= 5):
     - Iterates `(cmd, target)` in `scripts.items()`.
     - Skips if `not cmd.strip() or not target.strip()`.
     - Computes `mod = target.split(":", 1)[0].strip()`; if `mod` is non-empty, sets `cli_module_map[cmd] = mod`.
     - Returns `cli_module_map`.
5. Return 1-tuple `(RawSignal(...),)`:
   - `category="build_ci"`, `subcategory="build_ci.dependencies"`, `scope=scope`, `status="verified"`, `source_ref=rel_path`
   - `join_keys=(rel_path, f"python:{name}")` if `name` else `(rel_path,)`
   - `raw_fingerprint_input=f"build_ci.dependencies|{scope}|{rel_path}|python|{name}"`
   - `data={"ecosystem": "python", "name": name, "dependencies": deps, "optional_groups": optional_groups, "optional_dependencies": all_opt_deps, "scripts": scripts, "cli_module_map": cli_module_map}`

### 4.2 `parse_cargo_toml(rel_path: str, scope: str, content: str) -> tuple[RawSignal, ...]` (CC <= 6)
1. Validate inputs via `_validate_inputs(rel_path, scope, content)`.
2. Parse via `tomllib.loads(content)`.
   - On `tomllib.TOMLDecodeError as exc`: return 1-tuple `unknown` `RawSignal` with `data={"reason": "invalid_toml", "error": str(exc)}` (same shape as `parse_pyproject_toml`).
3. Extract fields using small helpers:
   - `name`: `package["name"]` if `isinstance(parsed.get("package"), dict)` and `isinstance(package.get("name"), str)` else `""`.
   - Helper `_sorted_table_keys(parsed: dict[str, object], key: str) -> list[str]` (CC <= 4): returns `sorted(k for k in table.keys() if isinstance(k, str))` if `isinstance(parsed.get(key), dict)` else `[]`.
     - `dependencies = _sorted_table_keys(parsed, "dependencies")`
     - `dev_dependencies = _sorted_table_keys(parsed, "dev-dependencies")`
   - Helper `_extract_cargo_bins(parsed: dict[str, object]) -> list[str]` (CC <= 6):
     - Reads `parsed.get("bin")` (`[[bin]]` array of tables).
     - If `isinstance(raw_bins, list)`: collect `entry["name"]` for each `entry` where `isinstance(entry, dict)` and `isinstance(entry.get("name"), str)` and `entry["name"].strip()`, returned `sorted`.
     - Else: `[]`.
4. Return 1-tuple `(RawSignal(...),)`:
   - `category="build_ci"`, `subcategory="build_ci.dependencies"`, `scope=scope`, `status="verified"`, `source_ref=rel_path`
   - `join_keys=(rel_path, f"rust:{name}")` if `name` else `(rel_path,)`
   - `raw_fingerprint_input=f"build_ci.dependencies|{scope}|{rel_path}|rust|{name}"`
   - `data={"ecosystem": "rust", "name": name, "dependencies": deps, "dev_dependencies": dev_deps, "bins": bins}`

### 4.3 `parse_github_workflow(rel_path: str, scope: str, content: str) -> tuple[RawSignal, ...]` (CC <= 3)
1. Validate inputs via `_validate_inputs(rel_path, scope, content)`.
2. Helper `_validate_workflow_text(content: str) -> str | None` (CC <= 6):
   - Returns an error detail string if invalid, else `None`:
     - Empty or whitespace-only (`not content.strip()`) -> `"empty_workflow"`.
     - Leading tab indentation on any non-blank line (`any(re.match(r"^[ \t]*\t.*\S", line) for line in lines)`) -> `"tab_indentation"`.
     - Missing top-level `jobs:` key (`not any(re.match(r"^jobs\s*:(?:\s*(?:#.*)?)$", line) for line in lines)`) -> `"missing_jobs"`.
   - If `_validate_workflow_text(content)` returns a `detail`, return 1-tuple `RawSignal`:
     - `category="build_ci"`, `subcategory="build_ci.unknowns"`, `scope=scope`, `status="unknown"`, `source_ref=rel_path`
     - `join_keys=(rel_path,)`
     - `raw_fingerprint_input=f"build_ci.unknowns|{scope}|{rel_path}|invalid_workflow|{detail}"`
     - `data={"reason": "invalid_workflow", "detail": detail}`
3. Pure line-based `run:` extraction:
   - Regex for `run:` key line: `_RUN_LINE_RE = re.compile(r"^(\s*)(?:-\s+)?(?P<key>run)\s*:\s*(.*)$")`
   - Regex for block scalar header: `_BLOCK_SCALAR_RE = re.compile(r"^[|>][+-]?\d*(?:\s+#.*)?$")`
   - Helper `_extract_run_steps(lines: list[str]) -> list[str]` (CC <= 6):
     - Iterates with index `i`. When `_RUN_LINE_RE.match(lines[i])` matches:
       - `run_col = match.start("key")` (exact column of `run`, cleanly separating block body lines from sibling keys like `shell:` or `if:` at the same column).
       - `raw_val = match.group(3).strip()`
       - If `_BLOCK_SCALAR_RE.match(raw_val)`:
         - Call `_consume_block_scalar(lines, i + 1, run_col) -> tuple[list[str], int]`.
         - Extend `run_steps` with returned command lines and advance `i` to returned index.
       - Else:
         - Call `_clean_single_line_run(raw_val) -> str`.
         - If non-empty and not starting with `#`, append to `run_steps`.
         - Advance `i += 1`.
   - Helper `_consume_block_scalar(lines: list[str], start_idx: int, run_col: int) -> tuple[list[str], int]` (CC <= 5):
     - Scans from `j = start_idx` while `j < len(lines)`:
       - Blank/whitespace-only line (`not lines[j].strip()`): skip and increment `j`.
       - Compute `indent = len(lines[j]) - len(lines[j].lstrip(" "))`.
       - If `indent <= run_col`: break (block ended).
       - `cmd = lines[j].strip()`. If `not cmd.startswith("#")`: append `cmd`.
       - Increment `j`.
     - Return `(commands, j)`.
   - Helper `_clean_single_line_run(raw_val: str) -> str` (CC <= 4):
     - If `len(raw_val) >= 2` and `raw_val[0] == raw_val[-1]` and `raw_val[0] in ("'", '"')`:
       - Return `raw_val[1:-1].strip()`.
     - Strip trailing YAML comment preceded by whitespace: `re.sub(r"\s+#.*$", "", raw_val).strip()`.
4. Helper `_detect_ci_tools(run_steps: list[str]) -> list[str]` (CC <= 4):
   - For each `tool` in `KNOWN_CI_TOOLS`, compile token pattern:
     - Split `tool` on spaces and join with `\s+` (handles multi-word tools `cargo test` and `zhiyi verify` even with multiple spaces).
     - Wrap with token boundaries: `rf"(?<![A-Za-z0-9_-]){escaped_parts}(?![A-Za-z0-9_-])"`.
     - This matches `pytest`, `python -m pytest`, `.venv/bin/pytest`, `ruff check . && mypy src`, `cargo test --all`, `zhiyi verify`, while rejecting substrings like `flake8-bugbear`, `mypytest`, `pytest_helper`, `ruffle`, `unittests`, `cargo testing`.
   - Return `sorted` list of unique matched tool names from `KNOWN_CI_TOOLS`.
5. Return 1-tuple `(RawSignal(...),)`:
   - `category="build_ci"`, `subcategory="build_ci.workflows"`, `scope=scope`, `status="verified"`, `source_ref=rel_path`
   - `join_keys=(rel_path,)`
   - `raw_fingerprint_input=f"build_ci.workflows|{scope}|{rel_path}|{','.join(tools)}"`
   - `data={"run_steps": run_steps, "tools": tools}`

### 4.4 `detect_manifest_ci_drift(dep_signals: tuple[RawSignal, ...], workflow_signals: tuple[RawSignal, ...]) -> tuple[RawSignal, ...]` (CC <= 7)
1. Validate both inputs via `_validate_signal_tuple(dep_signals, "dep_signals")` and `_validate_signal_tuple(workflow_signals, "workflow_signals")`.
2. Helper `_is_core_python_manifest(sig: RawSignal) -> bool` (CC <= 4):
   - Returns `True` iff `sig.scope == "core" and sig.subcategory == "build_ci.dependencies" and sig.status == "verified" and sig.data.get("ecosystem") == "python"`.
3. Helper `_is_core_workflow(sig: RawSignal) -> bool` (CC <= 3):
   - Returns `True` iff `sig.scope == "core" and sig.subcategory == "build_ci.workflows" and sig.status == "verified"`.
4. Helper `_extract_manifest_packages(sig: RawSignal) -> set[str]` (CC <= 6):
   - Iterates `field` in `("dependencies", "optional_dependencies")` (which includes `[project].dependencies`, `[project.optional-dependencies]`, and PEP 735 `[dependency-groups]` normalized names).
   - Reads `raw = sig.data.get(field)`; if `not isinstance(raw, list)`, continues.
   - For each `item` in `raw`: if `isinstance(item, str)`, normalizes via `_normalize_pkg_name(item)` and adds non-empty results to the returned `set[str]`.
5. Helper `_collect_core_python_packages(dep_signals: tuple[RawSignal, ...]) -> tuple[list[RawSignal], set[str]]` (CC <= 4):
   - Filters `dep_signals` with `_is_core_python_manifest(sig)` and sorts matching manifests by `sig.source_ref`.
   - Iterates over sorted manifests and updates `declared_packages` via `_extract_manifest_packages(manifest)`.
   - Returns `(core_python_manifests, declared_packages)`.
6. Helper `_collect_core_workflow_tools(workflow_signals: tuple[RawSignal, ...]) -> dict[str, set[str]]` (CC <= 6):
   - Filter signals with `_is_core_workflow(sig)`.
   - Map each `str` tool in `sig.data.get("tools", [])` to the set of workflow `source_ref`s invoking it.
7. Drift detection rules (all emitted signals have `category="build_ci"`, `subcategory="build_ci.drift"`, `scope="core"`, `status="gap"`):
   - **Rule A (`undeclared_ci_tool`)**:
     - Iterate `tool` in `sorted(_PYTHON_DECLARED_CI_TOOLS)` (`"flake8"`, `"mypy"`, `"pytest"`, `"ruff"`).
     - If `tool in tool_to_workflows` and `tool not in declared_packages`:
       - `workflows = sorted(tool_to_workflows[tool])`
       - Emit `RawSignal`:
         - `source_ref=workflows[0]`
         - `join_keys=(workflows[0], f"tool:{tool}")`
         - `raw_fingerprint_input=f"build_ci.drift|core|undeclared_ci_tool|{tool}|{','.join(workflows)}"`
         - `data={"kind": "undeclared_ci_tool", "tool": tool, "workflows": workflows}`
   - **Rule B (`no_ci_test_step`)**:
     - If `core_python_manifests` is non-empty and `set(tool_to_workflows.keys()).isdisjoint(_PYTHON_CI_TEST_TOOLS)`:
       - For each `manifest` in `core_python_manifests` (already sorted by `source_ref`):
         - Emit `RawSignal`:
           - `source_ref=manifest.source_ref`
           - `join_keys=(manifest.source_ref, "no_ci_test_step")`
           - `raw_fingerprint_input=f"build_ci.drift|core|no_ci_test_step|{manifest.source_ref}"`
           - `data={"kind": "no_ci_test_step", "manifest": manifest.source_ref}`
8. Return `tuple(drift_signals)`.
