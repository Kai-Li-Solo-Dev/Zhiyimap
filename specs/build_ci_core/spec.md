# Unit 5 Spec: `build_ci_core`

- **Language**: Python 3.11+
- **Dependencies**: None (stdlib only: `dataclasses`, `re`, `tomllib`; zero file/network/subprocess I/O, zero `sha256` hashing, zero `fact_id` generation)
- **Role in Architecture**: Pure parser for `pyproject.toml`, `Cargo.toml`, and GitHub Actions workflow text producing dependency/workflow raw signals, CLI entrypoint-to-module mappings for Unit 3 (`py_ast_signal_core`), and manifest-vs-CI drift flags.

## Constants & Valid Inputs
- `ALLOWED_SCOPES = frozenset({"core", "tests", "examples", "docs"})` (rejects `"ignored"` via `ValueError`).
- `KNOWN_CI_TOOLS = ("pytest", "ruff", "mypy", "flake8", "unittest", "cargo test", "zhiyi verify")`

## Output Contract: `RawSignal` (frozen dataclass)
Same 9-field raw-signal schema as Units 2–4 (no `fact_id`, no `sha256`):
- `category: str` — always `"build_ci"`
- `subcategory: str` — `"build_ci.dependencies"` | `"build_ci.workflows"` | `"build_ci.drift"` | `"build_ci.unknowns"`
- `scope: str`
- `status: str` — `"verified"` | `"gap"` | `"unknown"`
- `source_ref: str`
- `summary: str`
- `join_keys: tuple[str, ...]`
- `raw_fingerprint_input: str`
- `data: dict[str, object]`

## Required Pure Functions

1. `parse_pyproject_toml(rel_path: str, scope: str, content: str) -> tuple[RawSignal, ...]`
   - **Fail-closed (`ValueError`)**: invalid `rel_path` (empty/whitespace, leading/trailing `/`, `\`, `..`), `scope` not in `ALLOWED_SCOPES`, non-`str` `content`.
   - Uses `tomllib.loads(content)`:
     - On `tomllib.TOMLDecodeError`: return 1 fail-closed `RawSignal` (`subcategory="build_ci.unknowns"`, `status="unknown"`, `data={"reason": "invalid_toml", "error": str(exc)}`).
   - Extracts from `[project]`:
     - `name: str` (default `""`)
     - `dependencies: list[str]` (list of strings, else `[]`)
     - `optional_dependencies: dict[str, list[str]]` (flattened tool/package names)
     - `scripts: dict[str, str]` (e.g. `{"zhiyi": "zhiyi.cli.main:main"}`)
     - `cli_module_map: dict[str, str]` — for each `(cmd, target)` in `scripts` where both are non-empty strings, map `cmd -> target.split(":")[0].strip()`.
   - Returns 1 `RawSignal` (`subcategory="build_ci.dependencies"`, `status="verified"`, `data={"ecosystem": "python", "name": name, "dependencies": deps, "optional_groups": sorted(opt.keys()), "optional_dependencies": all_opt_deps, "scripts": scripts, "cli_module_map": cli_module_map}`).

2. `parse_cargo_toml(rel_path: str, scope: str, content: str) -> tuple[RawSignal, ...]`
   - **Fail-closed (`ValueError`)**: invalid `rel_path`, `scope` not in `ALLOWED_SCOPES`, non-`str` `content`.
   - Uses `tomllib.loads(content)`:
     - On `tomllib.TOMLDecodeError`: return 1 fail-closed `RawSignal` (`subcategory="build_ci.unknowns"`, `status="unknown"`, `data={"reason": "invalid_toml", "error": str(exc)}`).
   - Extracts `[package].name`, `[dependencies]` keys (sorted), `[dev-dependencies]` keys (sorted), and `[[bin]]` names (if any).
   - Returns 1 `RawSignal` (`subcategory="build_ci.dependencies"`, `status="verified"`, `data={"ecosystem": "rust", "name": name, "dependencies": deps, "dev_dependencies": dev_deps, "bins": bins}`).

3. `parse_github_workflow(rel_path: str, scope: str, content: str) -> tuple[RawSignal, ...]`
   - **Fail-closed (`ValueError`)**: invalid `rel_path`, `scope` not in `ALLOWED_SCOPES`, non-`str` `content`.
   - Pure line-based YAML extraction (stdlib only, no `PyYAML`):
     - If `content` is empty/whitespace or contains leading tab indentation (`\t` before non-whitespace) or has no `jobs:` key at all → return 1 fail-closed `RawSignal` (`subcategory="build_ci.unknowns"`, `status="unknown"`, `data={"reason": "invalid_workflow", ...}`).
     - Extract single-line `run: <cmd>` steps AND multi-line block `run: |` / `run: >` indented command lines.
     - Detect sorted unique `tools` from `KNOWN_CI_TOOLS` appearing as whole commands/tokens across extracted run steps.
   - Returns 1 `RawSignal` (`subcategory="build_ci.workflows"`, `status="verified"`, `data={"run_steps": run_steps, "tools": tools}`).

4. `detect_manifest_ci_drift(dep_signals: tuple[RawSignal, ...], workflow_signals: tuple[RawSignal, ...]) -> tuple[RawSignal, ...]`
   - **Fail-closed (`ValueError`)**: inputs not tuples of `RawSignal`.
   - Considers only `scope == "core"` `build_ci.dependencies` (Python ecosystem) and `build_ci.workflows` signals.
   - Extracts normalized package names (lowercase, stripping version specifiers like `>=`, `==`, `[extra]`) from `dependencies` + `optional_dependencies`.
   - Collects all Python tools (`{"pytest", "ruff", "mypy", "flake8"}`) invoked in `workflow_signals`.
   - If a Python tool in `{"pytest", "ruff", "mypy", "flake8"}` is run in CI workflows (`core`) but NOT declared in any `core` `pyproject.toml` `dependencies` or `optional_dependencies` → emit 1 `RawSignal` (`subcategory="build_ci.drift"`, `scope="core"`, `status="gap"`, `data={"kind": "undeclared_ci_tool", "tool": tool, "workflows": [...]}`).
   - If a Python manifest exists in `core` and NO `core` CI workflow runs any test tool (`pytest`, `unittest`, `zhiyi verify`) → emit 1 `RawSignal` (`subcategory="build_ci.drift"`, `scope="core"`, `status="gap"`, `data={"kind": "no_ci_test_step", "manifest": manifest_ref}`).

- Keep EVERY function strictly at cyclomatic complexity `<= 10`.
## v2.0 Addendum — PEP 735 `[dependency-groups]` Support
- In `parse_pyproject_toml(rel_path, scope, text)`:
  - In addition to `[project.dependencies]` and `[project.optional-dependencies]`, also parse PEP 735 `[dependency-groups]` table (if present and a dict).
  - For each group in `[dependency-groups]`, iterate its list entries: include string entries (normalizing requirement name the same way as project dependencies) and ignore non-string entries such as `{include-group = "..."}` dicts.
  - Add extracted dependency names into the same declared dependency set/list emitted by `parse_pyproject_toml`, so CI tools declared under `[dependency-groups]` (e.g., `ruff`, `pytest`) are recognized as declared dependencies and do NOT trigger false `build_ci.drift` gaps.
- Keep AST McCabe `CC <= 8` for every function/helper.
