# Unit 3 Spec: `py_ast_signal_core`

- **Language**: Python 3.11+
- **Dependencies**: None (stdlib only: `ast`, `dataclasses`; zero file/network/subprocess I/O, zero `sha256` hashing, zero `fact_id` generation)
- **Role in Architecture**: Pure Python AST raw-signal extractor serving `interfaces`, `hotspots`, and `verification` categories, with fail-closed `unknown` tagging for unsupported non-Python source files and CLI-entrypoint test tracking.

## Constants & Valid Inputs
- `ALLOWED_SCOPES = frozenset({"core", "tests", "examples", "docs"})` (note: `"ignored"` is rejected via `ValueError`).
- `DEFAULT_COMPLEXITY_THRESHOLD = 10`
- `BRANCH_NODES = (ast.If, ast.For, ast.AsyncFor, ast.While, ast.Try, ast.ExceptHandler, ast.With, ast.AsyncWith, ast.IfExp, ast.Match)`

## Output Contract: `RawSignal` (frozen dataclass)
Same 9-field raw-signal schema as Unit 2 (no `fact_id`, no `sha256`):
- `category: str` — `"interfaces"` | `"hotspots"` | `"verification"`
- `subcategory: str` — `"interfaces.modules"` | `"interfaces.public_api"` | `"interfaces.imports"` | `"hotspots.complexity"` | `"hotspots.unparseable"` | `"verification.unreferenced_modules"`
- `scope: str`
- `status: str` — `"verified"` | `"gap"` | `"unknown"`
- `source_ref: str`
- `summary: str`
- `join_keys: tuple[str, ...]`
- `raw_fingerprint_input: str`
- `data: dict[str, object]`

## Required Pure Functions

1. `compute_cyclomatic_approx(node: ast.AST) -> int`
   - Starts at `1`.
   - Walks `ast.walk(node)`: adds `1` for each node in `BRANCH_NODES`, and `max(0, len(child.values) - 1)` for each `ast.BoolOp`.
   - Fail-closed: raises `ValueError` if `node` is not an `ast.AST`.

2. `extract_source_signals(rel_path: str, scope: str, content: str, complexity_threshold: int = 10) -> tuple[RawSignal, ...]`
   - **Fail-closed (`ValueError`)**:
     - `rel_path` is not a non-empty `str`, starts/ends with `/`, contains `\`, or has any `..` segment.
     - `scope` not in `ALLOWED_SCOPES`, or `scope == "tests"` (test files belong to `extract_test_references`).
     - `content` is not a `str`.
     - `complexity_threshold` is not an `int` (or is `bool`) or `< 1`.
   - **Non-Python source file** (`not rel_path.endswith(".py")`):
     - Emit 1 fail-closed `RawSignal`: `category="hotspots"`, `subcategory="hotspots.unparseable"`, `scope=scope`, `status="unknown"`, `source_ref=rel_path`, `data={"reason": "unsupported_language", "ext": ext}` (where `ext` is `".rs"`, `".ts"`, or `""` if no dot in filename).
   - **Python syntax error** (`ast.parse` raises `SyntaxError`):
     - Emit 1 fail-closed `RawSignal`: `category="hotspots"`, `subcategory="hotspots.unparseable"`, `scope=scope`, `status="unknown"`, `source_ref=f"{rel_path}:{lineno}"`, `data={"reason": "syntax_error", "msg": exc.msg, "line": lineno}`.
   - **Valid Python AST**:
     - Inspect top-level `tree.body`:
       - Top-level `FunctionDef` / `AsyncFunctionDef`: increment `func_count`, compute `cc`, record public signature `def name(arg1, arg2)` if `not name.startswith("_")`, emit `hotspots.complexity` (`status="gap"`) if `cc >= complexity_threshold`.
       - Top-level `ClassDef`: record `class Name` if `not name.startswith("_")`; for each direct method (`FunctionDef`/`AsyncFunctionDef` in `node.body`), increment `func_count`, compute `cc`, emit `hotspots.complexity` (`status="gap"`, symbol `f"{cls.name}.{method.name}"`) if `cc >= complexity_threshold`.
       - Top-level `Import` / `ImportFrom`: collect module names (`"." * node.level + (node.module or "")` for `ImportFrom`).
     - Always emit 1 `interfaces.modules` (`status="verified"`, `data={"loc": len(content.splitlines()), "public_count": len(pub_symbols), "func_count": func_count, "max_cc": max_cc}`).
     - Emit 1 `interfaces.public_api` (`status="verified"`, `data={"symbols": list(pub_symbols)}`) if `pub_symbols` is non-empty.
     - Emit 1 `interfaces.imports` (`status="verified"`, `data={"imports": sorted_unique_imports}`) if `imports` is non-empty.
     - Emit all `hotspots.complexity` signals in source line order.

3. `extract_test_references(rel_path: str, content: str, cli_entrypoints: tuple[str, ...] = ()) -> tuple[str, ...]`
   - **Fail-closed (`ValueError`)**: invalid `rel_path`, non-`str` `content`, or `cli_entrypoints` not a `tuple` of non-empty `str`.
   - Parses `content` with `ast.parse`; if `SyntaxError`, returns `()`.
   - Collects deduplicated sorted strings from:
     - `ast.Import`: full `alias.name` and final segment `alias.name.split(".")[-1]`.
     - `ast.ImportFrom`: `node.module` (and its final segment) if present, plus each `alias.name`.
     - `ast.Constant` string values: (a) dotted identifiers matching `[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)+` (len <= 80), and (b) exact matches to any string in `cli_entrypoints`.

4. `find_unreferenced_core_modules(core_module_paths: tuple[str, ...], test_file_paths: tuple[str, ...], all_test_refs: frozenset[str] | set[str], cli_module_map: dict[str, str] | None = None) -> tuple[RawSignal, ...]`
   - **Fail-closed (`ValueError`)**: invalid container/element types.
   - Iterates `core_module_paths` (skipping files not ending in `.py` or whose filename is `__init__.py`).
   - For each module `mod` (e.g. `zhiyi/cli/main.py` -> `dotted="zhiyi.cli.main"`, `stem="main"`):
     - Referenced if ANY of:
       1. `dotted in all_test_refs` or `stem in all_test_refs`
       2. Any `ref` in `all_test_refs` starts with `dotted + "."` or ends with `"." + stem`
       3. `stem.lower()` appears in any `test_file_paths` entry (case-insensitive)
       4. `cli_module_map` has an `(entrypoint, target_dotted)` where `entrypoint in all_test_refs` and (`dotted == target_dotted` or `target_dotted.startswith(dotted + ".")` or `dotted.startswith(target_dotted + ".")`)
     - Otherwise emit 1 `RawSignal`: `category="verification"`, `subcategory="verification.unreferenced_modules"`, `scope="core"`, `status="gap"`, `source_ref=mod`, `data={"module": mod, "dotted": dotted}`.

- Keep EVERY function strictly at cyclomatic complexity `<= 10`.

## v1.1 Addendum: Relative Import Resolution
- Add pure function `resolve_relative_import(rel_path: str, level: int, module: str | None) -> str`:
  - **Fail-closed (`ValueError`)**: invalid `rel_path`, `level` not an `int` (or is `bool`) or `< 0`, or `module` is not `None` and not `str`.
  - When `level == 0`: return `module or ""`.
  - When `level > 0`: compute package segments from `rel_path` by dropping the filename (e.g. `aider/coders/editblock_coder.py` -> `["aider", "coders"]`; `foo.py` -> `[]`).
  - Pop `level - 1` parent segments from the package segments. If `level - 1 > len(package_segments)` (escapes repo root), fall back to `"." * level + (module or "")`.
  - Otherwise join remaining package segments + (`module.split(".")` if `module` is non-empty else `[]`) with `"."`. If the resulting string is empty, fall back to `"." * level`.
- In `extract_source_signals`, for top-level `ast.ImportFrom`:
  - When `node.level > 0`, resolve via `resolve_relative_import(rel_path, node.level, node.module)` instead of emitting raw leading dots (e.g. `from .base_coder import Coder` in `aider/coders/editblock_coder.py` emits `"aider.coders.base_coder"`).
  - If `node.level > 0` and `node.module is None`, for each `alias` in `node.names` (where `alias.name != "*"`), emit `resolve_relative_import(rel_path, node.level, alias.name)` so `from . import utils` resolves to `"aider.coders.utils"`.

## v1.2 Addendum: Function-Local (Lazy) Import Extraction
- In `extract_source_signals`, collect `ast.Import` and `ast.ImportFrom` across the entire module AST (`ast.walk(tree)`) rather than only top-level `tree.body`, so function-local / lazy imports (e.g., `from sweagent.run.hooks.swe_bench_evaluate import SweBenchEvaluate` inside a method) are included in `interfaces.imports` (with relative imports still resolved via `resolve_relative_import`).
- Public API extraction (`interfaces.public_api`) and complexity/function counting remain top-level functions and direct class methods as before.
## v2.0 Addendum — True Unreferenced Modules & `__main__.py` Exemption
- Update `find_unreferenced_core_modules` signature with an optional keyword-only (or defaulted) parameter:
  `core_imported_modules: frozenset[str] = frozenset()` (default empty frozenset preserves backward compatibility).
  - If `core_imported_modules` is not a `frozenset` or contains non-str elements, raise `ValueError`.
- **Exempt entry-point files**: Any core path whose basename is `"__main__.py"` MUST NOT be flagged as unreferenced.
- **Core-importer awareness**: Combine `effective_refs = all_test_refs | core_imported_modules` when checking whether a core module (by dotted module name, stem, or CLI entrypoint mapping) is referenced. A core module that is imported by other core modules (e.g., `legacy.py` or `utils/log.py`) is objectively referenced and MUST NOT be falsely labeled unreferenced.
- Keep AST McCabe `CC <= 8` for every function/helper.

## v2.1 Addendum — Pure Single-File Import Syntax Details
- **Strict Single-File Purity**: Unit 3 remains strictly single-file with zero global repo state. Do **NOT** introduce `known_modules` or `build_known_modules` into `py_ast_signal_core`.
- **Signature**: Update `extract_source_signals` to add a keyword-only boolean parameter (preserving existing v2.0 parameter names and defaults for full backward compatibility):
  `extract_source_signals(rel_path: str, scope: str, content: str, complexity_threshold: int = DEFAULT_COMPLEXITY_THRESHOLD, *, include_import_details: bool = False) -> tuple[RawSignal, ...]`
  - **Fail-closed validation**: Validate upfront alongside `rel_path`, `scope`, `content`, and `complexity_threshold` (before non-Python or `ast.parse` handling):
    `if not isinstance(include_import_details, bool): raise ValueError("include_import_details must be a bool")`.
- **Zero `fact_id` Churn & Zero Relative-Import Regressions**:
  - `data["imports"]`, `summary`, `join_keys`, and `raw_fingerprint_input` on `interfaces.imports` MUST remain **100% identical to v2.0** regardless of whether `include_import_details` is `False` or `True`.
  - The signal emission guard remains `if imports:` (so files containing only `from . import *`, top-level or lazy, still emit no `interfaces.imports` signal, matching v2.0).
  - When `include_import_details=False` (default): `data == {"imports": sorted_imports}` (100% v2.0 parity).
- **Pure Syntax-Level Details (`include_import_details=True`)**:
  - When `imports` is non-empty and `include_import_details=True`, `interfaces.imports` `data` contains:
    - `"imports": sorted_imports` — exact v2.0 sorted unique module list.
    - `"direct_imports": sorted_direct_imports` — sorted unique `list[str]` of module names (`alias.name`, ignoring `as` aliases) from `ast.Import` statements **only** across `ast.walk(tree)` (never `ast.ImportFrom`).
    - `"from_imports": sorted_from_imports` — `dict[str, list[str]]` sorted by key, mapping each resolved `base` to a sorted unique `list[str]` of `alias.name` values (including `"*"`, ignoring `as` aliases) from `ast.ImportFrom` statements across `ast.walk(tree)`:
      - For `node.level == 0`: `base = node.module or ""`.
      - For `node.level > 0`: `base = resolve_relative_import(rel_path, node.level, node.module)`.
      - Include `(base, alias.name)` **only** when `bool(base) and not base.startswith(".")` (so empty, dot-only, or root-escaped bases such as `"."`, `".."`, `"..."`, or `"...x"` never appear as keys in `from_imports`, while `data["imports"]` still preserves exact v2.0 records).
- **Invariants**: Stdlib-only (`ast`, `dataclasses`, `re`), zero I/O, and every function/helper strictly at AST McCabe `CC <= 8`.
