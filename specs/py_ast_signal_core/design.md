# Design: `py_ast_signal_core` (v2.1)

## 1. Module Overview & Constraints
- **Module**: `py_ast_signal_core.py`
- **Python**: 3.11+
- **Allowed Imports (stdlib only)**: `ast`, `dataclasses` (`dataclass`), `re`
- **Forbidden**: Any file, network, or subprocess I/O; `hashlib` / `sha256`; `fact_id` generation; global repo state (`known_modules`, `build_known_modules`).
- **Complexity Budget**: Every function and helper in `py_ast_signal_core.py` MUST have AST McCabe cyclomatic complexity `CC <= 8` (strict cap `<= 10`), as measured by `compute_cyclomatic_approx`.

---

## 2. Public Constants & Data Model

```python
ALLOWED_SCOPES: frozenset[str] = frozenset({"core", "tests", "examples", "docs"})
DEFAULT_COMPLEXITY_THRESHOLD: int = 10
BRANCH_NODES: tuple[type[ast.AST], ...] = (
    ast.If,
    ast.For,
    ast.AsyncFor,
    ast.While,
    ast.Try,
    ast.ExceptHandler,
    ast.With,
    ast.AsyncWith,
    ast.IfExp,
    ast.Match,
)

_DOTTED_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)+$")
_MAX_DOTTED_REF_LEN = 80
_EXEMPT_BASENAMES: frozenset[str] = frozenset({"__init__.py", "__main__.py"})
```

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

---

## 3. Shared Validation Helpers (Fail-Closed `ValueError`)

### `_validate_rel_path(rel_path: object) -> str` (CC <= 7)
Raises `ValueError` if any of the following hold:
1. `not isinstance(rel_path, str)` or `rel_path == ""`
2. `rel_path.startswith("/")` or `rel_path.endswith("/")`
3. `"\\" in rel_path` or `".." in rel_path.split("/")`

Returns `rel_path`.

### `_validate_include_import_details(include_import_details: object) -> None` (CC <= 2) *(v2.1)*
1. Raise `ValueError("include_import_details must be a bool")` if `not isinstance(include_import_details, bool)`. (Rejects `int` such as `0`/`1`, `str` such as `"true"`, `None`, etc.)

### `_validate_source_inputs(rel_path: object, scope: object, content: object, complexity_threshold: object, include_import_details: object = False) -> None` (CC <= 8) *(v2.1)*
1. Call `_validate_rel_path(rel_path)`.
2. Raise `ValueError` if `not isinstance(scope, str)` or `scope not in ALLOWED_SCOPES` or `scope == "tests"`. (Rejects `"ignored"`, `"tests"`, unknown scopes, empty strings, and non-strings.)
3. Raise `ValueError` if `not isinstance(content, str)`.
4. Raise `ValueError` if `isinstance(complexity_threshold, bool)` or `not isinstance(complexity_threshold, int)` or `complexity_threshold < 1`.
5. Call `_validate_include_import_details(include_import_details)` (delegated to keep `_validate_source_inputs` at `CC <= 8` while validating upfront before non-Python or `ast.parse` handling).

### `_validate_relative_import_inputs(rel_path: object, level: object, module: object) -> None` (CC <= 6)
1. Call `_validate_rel_path(rel_path)`.
2. Raise `ValueError` if `isinstance(level, bool)` or `not isinstance(level, int)` or `level < 0`.
3. Raise `ValueError` if `module is not None` and `not isinstance(module, str)`.

### `_validate_test_ref_inputs(rel_path: object, content: object, cli_entrypoints: object) -> None` (CC <= 6)
1. Call `_validate_rel_path(rel_path)`.
2. Raise `ValueError` if `not isinstance(content, str)`.
3. Raise `ValueError` if `not isinstance(cli_entrypoints, tuple)`.
4. For each `entry` in `cli_entrypoints`, raise `ValueError` if `not isinstance(entry, str)` or `entry == ""`.

### `_validate_path_tuple(paths: object, name: str) -> None` (CC <= 3)
1. Raise `ValueError` if `not isinstance(paths, tuple)`.
2. Call `_validate_rel_path(item)` for each `item` in `paths`.

### `_validate_ref_set(all_test_refs: object) -> None` (CC <= 5)
1. Raise `ValueError` if `not isinstance(all_test_refs, (set, frozenset))`.
2. For each `ref` in `all_test_refs`, raise `ValueError` if `not isinstance(ref, str)` or `ref == ""`.

### `_validate_cli_map(cli_module_map: object) -> None` (CC <= 8)
1. If `cli_module_map is None`, return.
2. Raise `ValueError` if `not isinstance(cli_module_map, dict)`.
3. For each `key, val` in `cli_module_map.items()`, raise `ValueError` if `not isinstance(key, str)` or `key == ""` or `not isinstance(val, str)` or `val == ""`.

### `_validate_core_imported_modules(core_imported_modules: object) -> None` (CC <= 5) *(v2.0)*
1. Raise `ValueError` if `not isinstance(core_imported_modules, frozenset)`. (Strictly requires `frozenset`; rejects mutable `set`, `list`, `tuple`, `dict`, `str`, `None`, etc.)
2. For each `item` in `core_imported_modules`, raise `ValueError` if `not isinstance(item, str)` or `item == ""`.

---

## 4. Public Function Specifications & Helper Decomposition

### 4.1 `compute_cyclomatic_approx(node: ast.AST) -> int` (CC <= 5)
- **Validation**: If `not isinstance(node, ast.AST)`, raise `ValueError("node must be an ast.AST")`.
- **Logic**:
  - Start with `cc = 1`.
  - Iterate `child` in `ast.walk(node)`:
    - If `isinstance(child, BRANCH_NODES)`: `cc += 1`.
    - Else if `isinstance(child, ast.BoolOp)`: `cc += max(0, len(child.values) - 1)`.
  - Return `cc`.

---

### 4.2 `resolve_relative_import(rel_path: str, level: int, module: str | None) -> str` (CC <= 6)
- **Validation**: Call `_validate_relative_import_inputs(rel_path, level, module)` (fail-closed `ValueError` on invalid `rel_path`, `bool`/non-`int`/`< 0` `level`, or non-`str` non-`None` `module`).
- **Logic**:
  1. Normalize `mod = module or ""`.
  2. **Absolute import (`level == 0`)**: return `mod` (`None` or `""` -> `""`; `"os.path"` -> `"os.path"`).
  3. **Relative import (`level > 0`)**:
     - Compute `pkg_segments = rel_path.split("/")[:-1]` by dropping the filename (e.g. `"aider/coders/editblock_coder.py"` -> `["aider", "coders"]`; `"aider/coders/__init__.py"` -> `["aider", "coders"]`; `"foo.py"` -> `[]`).
     - Compute `up = level - 1` (number of parent package segments to pop).
     - **Escapes repo root (`up > len(pkg_segments)`)**: fall back to `"." * level + mod` (e.g. `("aider/coders/editblock_coder.py", 4, "outside")` -> `"....outside"`; `("aider/coders/editblock_coder.py", 4, None)` -> `"...."`; `("foo.py", 2, "parent")` -> `"..parent"`; `("foo.py", 2, None)` -> `".."`).
     - **Within repo root (`up <= len(pkg_segments)`)**:
       - `base = pkg_segments[: len(pkg_segments) - up]`
       - `extra = mod.split(".") if mod else []`
       - `joined = ".".join(base + extra)`
       - Return `joined or ("." * level)`.
- **Explicit Edge Cases**:
  - Same-package relative import: `("aider/coders/editblock_coder.py", 1, "base_coder")` -> `"aider.coders.base_coder"`; `("aider/coders/editblock_coder.py", 1, "sub.mod")` -> `"aider.coders.sub.mod"`.
  - Parent-package relative import: `("aider/coders/editblock_coder.py", 2, "utils.io")` -> `"aider.utils.io"`.
  - Reaching repo root with non-empty `module`: `("aider/coders/editblock_coder.py", 3, "top_mod")` -> `"top_mod"`; `("foo.py", 1, "bar")` -> `"bar"`.
  - Non-empty remaining package with `module` as `None` or `""`: `("aider/coders/editblock_coder.py", 1, None)` -> `"aider.coders"`; `("aider/coders/editblock_coder.py", 2, "")` -> `"aider"`.
  - Empty joined result (`base == []` and `mod == ""`): falls back to `"." * level`, e.g. `("aider/coders/editblock_coder.py", 3, None)` -> `"..."`; `("aider/coders/editblock_coder.py", 3, "")` -> `"..."`; `("foo.py", 1, None)` -> `"."`; `("foo.py", 1, "")` -> `"."`.

---

### 4.3 `extract_source_signals(rel_path: str, scope: str, content: str, complexity_threshold: int = DEFAULT_COMPLEXITY_THRESHOLD, *, include_import_details: bool = False) -> tuple[RawSignal, ...]` (CC <= 6) *(v2.1)*
- **Validation**: Call `_validate_source_inputs(rel_path, scope, content, complexity_threshold, include_import_details)`.

- **Branch 1: Non-Python source file (`not rel_path.endswith(".py")`)**
  - Delegate to `_make_unparseable_non_python_signal(rel_path, scope)` (CC <= 3):
    - Extract filename: `filename = rel_path.rsplit("/", 1)[-1]`.
    - Compute extension: `ext = "." + filename.rsplit(".", 1)[-1] if "." in filename else ""`. (Note: `"dir.v1/Makefile"` yields `ext = ""`; `"src/lib.rs"` yields `".rs"`; `"web/app.ts"` yields `".ts"`.)
    - Emit 1 `RawSignal`:
      - `category = "hotspots"`
      - `subcategory = "hotspots.unparseable"`
      - `scope = scope`
      - `status = "unknown"`
      - `source_ref = rel_path`
      - `summary = f"Unsupported non-Python source file: {rel_path} (ext={ext or '<none>'})"`
      - `join_keys = (rel_path,)`
      - `raw_fingerprint_input = f"hotspots.unparseable|{scope}|{rel_path}|unsupported_language|{ext}"`
      - `data = {"reason": "unsupported_language", "ext": ext}`
  - Return `(signal,)`.

- **Branch 2: Python `SyntaxError`**
  - Call `ast.parse(content, filename=rel_path)`.
  - On `SyntaxError as exc`, delegate to `_make_syntax_error_signal(rel_path, scope, exc)` (CC <= 3):
    - `lineno = exc.lineno if isinstance(exc.lineno, int) and exc.lineno > 0 else 1`
    - `msg = exc.msg`
    - Emit 1 `RawSignal`:
      - `category = "hotspots"`
      - `subcategory = "hotspots.unparseable"`
      - `scope = scope`
      - `status = "unknown"`
      - `source_ref = f"{rel_path}:{lineno}"`
      - `summary = f"Python syntax error in {rel_path}:{lineno}: {msg}"`
      - `join_keys = (rel_path,)`
      - `raw_fingerprint_input = f"hotspots.unparseable|{scope}|{rel_path}:{lineno}|syntax_error|{msg}"`
      - `data = {"reason": "syntax_error", "msg": msg, "line": lineno}`
  - Return `(signal,)`.

- **Branch 3: Valid Python AST**
  - Helper `_format_func_signature(node: ast.FunctionDef | ast.AsyncFunctionDef) -> str` (CC <= 3):
    - Collect parameter names in order: `[a.arg for a in node.args.posonlyargs]`, `[a.arg for a in node.args.args]`, `f"*{node.args.vararg.arg}"` (if present), `[a.arg for a in node.args.kwonlyargs]`, `f"**{node.args.kwarg.arg}"` (if present).
    - Return `f"def {node.name}({', '.join(params)})"`.
  - Helper `_make_complexity_signal(rel_path: str, scope: str, symbol: str, cc: int, threshold: int, lineno: int) -> RawSignal` (CC <= 1):
    - `category = "hotspots"`
    - `subcategory = "hotspots.complexity"`
    - `scope = scope`
    - `status = "gap"`
    - `source_ref = f"{rel_path}:{lineno}"`
    - `summary = f"High cyclomatic complexity in {symbol} (cc={cc} >= {threshold})"`
    - `join_keys = (rel_path, symbol)`
    - `raw_fingerprint_input = f"hotspots.complexity|{scope}|{rel_path}:{lineno}|{symbol}|{cc}"`
    - `data = {"symbol": symbol, "cc": cc, "threshold": threshold, "line": lineno}`
  - Helper `_inspect_func_node(node: ast.FunctionDef | ast.AsyncFunctionDef, rel_path: str, scope: str, threshold: int) -> tuple[list[str], int, list[RawSignal]]` (CC <= 3):
    - Compute `cc = compute_cyclomatic_approx(node)`.
    - `pubs = [_format_func_signature(node)] if not node.name.startswith("_") else []`.
    - `hotspots = [_make_complexity_signal(rel_path, scope, node.name, cc, threshold, node.lineno)] if cc >= threshold else []`.
    - Return `(pubs, cc, hotspots)`.
  - Helper `_inspect_class_node(cls_node: ast.ClassDef, rel_path: str, scope: str, threshold: int) -> tuple[list[str], int, int, list[RawSignal]]` (CC <= 5):
    - `pubs = [f"class {cls_node.name}"] if not cls_node.name.startswith("_") else []`.
    - Iterate direct children `member` in `cls_node.body`:
      - If `isinstance(member, (ast.FunctionDef, ast.AsyncFunctionDef))`:
        - Increment local `method_count`, compute `cc = compute_cyclomatic_approx(member)`, update `local_max_cc`.
        - If `cc >= threshold`, append `_make_complexity_signal(rel_path, scope, f"{cls_node.name}.{member.name}", cc, threshold, member.lineno)`.
    - Return `(pubs, method_count, local_max_cc, hotspots)`.
  - Helper `_collect_source_import_from(node: ast.ImportFrom, rel_path: str, imports: set[str]) -> None` (CC <= 6):
    - Unchanged from v2.0 (guarantees zero `imports` / `fact_id` churn):
    - If `node.level == 0`: add `node.module or ""` to `imports` and return.
    - If `node.module is not None`: add `resolve_relative_import(rel_path, node.level, node.module)` to `imports` and return.
    - Otherwise (`node.level > 0` and `node.module is None`): iterate `alias` in `node.names`; if `alias.name != "*"`, add `resolve_relative_import(rel_path, node.level, alias.name)` to `imports`.
  - Helper `_collect_source_import(node: ast.Import | ast.ImportFrom, rel_path: str, imports: set[str]) -> None` (CC <= 3):
    - If `isinstance(node, ast.Import)`: for each `alias` in `node.names`, add `alias.name` to `imports`.
    - Else (`ast.ImportFrom`): call `_collect_source_import_from(node, rel_path, imports)`.
  - Helper `_collect_all_source_imports(tree: ast.Module, rel_path: str) -> set[str]` (CC <= 3) *(v1.2)*:
    - Traverse `node` in `ast.walk(tree)` calling `_collect_source_import` for every `ast.Import` / `ast.ImportFrom` regardless of nesting depth.
    - Return `imports`.
  - Helper `_collect_from_import_details(node: ast.ImportFrom, rel_path: str, from_imports: dict[str, set[str]]) -> None` (CC <= 6) *(v2.1)*:
    - Compute `base = (node.module or "") if node.level == 0 else resolve_relative_import(rel_path, node.level, node.module)`.
    - If `not base or base.startswith(".")`: return (omits empty, dot-only, and root-escaped bases such as `"."`, `".."`, `"..."`, `"...x"` from `from_imports` keys).
    - Obtain `names = from_imports.setdefault(base, set())` and add `alias.name` (verbatim, including `"*"`, ignoring `alias.asname`) for every `alias` in `node.names`.
  - Helper `_collect_all_source_import_details(tree: ast.Module, rel_path: str) -> tuple[list[str], dict[str, list[str]]]` (CC <= 5) *(v2.1)*:
    - Initialize `direct_imports: set[str] = set()` and `from_imports: dict[str, set[str]] = {}`.
    - Traverse `node` in `ast.walk(tree)`:
      - If `isinstance(node, ast.Import)`: for each `alias` in `node.names`, add `alias.name` (ignoring `alias.asname`) to `direct_imports`.
      - Else if `isinstance(node, ast.ImportFrom)`: call `_collect_from_import_details(node, rel_path, from_imports)`.
    - Return `(sorted(direct_imports), {k: sorted(from_imports[k]) for k in sorted(from_imports)})`.
  - Helper `_make_imports_signal(rel_path: str, scope: str, imports: set[str], tree: ast.Module, include_import_details: bool) -> RawSignal` (CC <= 2) *(v2.1)*:
    - `sorted_imports = sorted(imports)`
    - `data: dict[str, object] = {"imports": sorted_imports}`
    - If `include_import_details`:
      - `direct_imports, from_imports = _collect_all_source_import_details(tree, rel_path)`
      - `data["direct_imports"] = direct_imports`
      - `data["from_imports"] = from_imports`
    - Construct `RawSignal` with `summary`, `join_keys`, and `raw_fingerprint_input` derived **solely** from `sorted_imports` (100% identical to v2.0 whether `include_import_details` is `False` or `True`).
  - Helper `_inspect_top_level_body(tree: ast.Module, rel_path: str, scope: str, threshold: int) -> tuple[list[str], int, int, list[RawSignal]]` (CC <= 4):
    - Initialize `pub_symbols: list[str] = []`, `func_count = 0`, `max_cc = 0`, `hotspots: list[RawSignal] = []`.
    - Walk `node` in `tree.body` in source order (public API, function counting, and complexity hotspots remain strictly top-level functions and direct class methods—nested functions and definitions inside conditional/try blocks are NOT counted):
      - `FunctionDef` / `AsyncFunctionDef`: call `_inspect_func_node`, increment `func_count`, update `max_cc`, `pub_symbols.extend(pubs)`, `hotspots.extend(fn_hotspots)`.
      - `ClassDef`: call `_inspect_class_node`, add `method_count` to `func_count`, update `max_cc`, `pub_symbols.extend(pubs)`, `hotspots.extend(cls_hotspots)`.
    - Return `(pub_symbols, func_count, max_cc, hotspots)`.

  - **Exact Signal Ordering**:
    1. **Always 1 `interfaces.modules`**:
       - `category = "interfaces"`, `subcategory = "interfaces.modules"`, `scope = scope`, `status = "verified"`, `source_ref = rel_path`
       - `loc = len(content.splitlines())`
       - `summary = f"Module {rel_path}: {loc} LOC, {len(pub_symbols)} public symbols, {func_count} functions, max CC {max_cc}"`
       - `join_keys = (rel_path,)`
       - `raw_fingerprint_input = f"interfaces.modules|{scope}|{rel_path}|{loc}|{len(pub_symbols)}|{func_count}|{max_cc}"`
       - `data = {"loc": loc, "public_count": len(pub_symbols), "func_count": func_count, "max_cc": max_cc}`
    2. **1 `interfaces.public_api` (only if `pub_symbols` is non-empty)**:
       - `category = "interfaces"`, `subcategory = "interfaces.public_api"`, `scope = scope`, `status = "verified"`, `source_ref = rel_path`
       - `summary = f"Public API for {rel_path}: {len(pub_symbols)} symbols"`
       - `join_keys = (rel_path,)`
       - `raw_fingerprint_input = f"interfaces.public_api|{scope}|{rel_path}|" + ",".join(pub_symbols)`
       - `data = {"symbols": list(pub_symbols)}` (in source declaration order)
    3. **1 `interfaces.imports` (only if `imports` is non-empty)**:
       - Emitted via `_make_imports_signal(rel_path, scope, imports, tree, include_import_details)`.
       - `category = "interfaces"`, `subcategory = "interfaces.imports"`, `scope = scope`, `status = "verified"`, `source_ref = rel_path`
       - `summary = f"Imports for {rel_path}: {len(sorted_imports)} modules"`
       - `join_keys = (rel_path,)`
       - `raw_fingerprint_input = f"interfaces.imports|{scope}|{rel_path}|" + ",".join(sorted_imports)`
       - `data`:
         - When `include_import_details=False`: `{"imports": sorted_imports}`
         - When `include_import_details=True`: `{"imports": sorted_imports, "direct_imports": sorted_direct_imports, "from_imports": sorted_from_imports}`
    4. **All `hotspots.complexity` signals in source line order** (for both top-level functions and class methods, including private ones with `cc >= complexity_threshold`).

---

### 4.4 `extract_test_references(rel_path: str, content: str, cli_entrypoints: tuple[str, ...] = ()) -> tuple[str, ...]` (CC <= 4)
- **Validation**: Call `_validate_test_ref_inputs(rel_path, content, cli_entrypoints)`.
- **Parse**: `ast.parse(content, filename=rel_path)`. On `SyntaxError`, return `()`.
- **Collection Helpers**:
  - `_collect_import_refs(node: ast.Import, refs: set[str]) -> None` (CC <= 2):
    - For each `alias` in `node.names`, add `alias.name` and `alias.name.split(".")[-1]`.
  - `_collect_import_from_refs(node: ast.ImportFrom, refs: set[str]) -> None` (CC <= 3):
    - If `node.module`: add `node.module` and `node.module.split(".")[-1]`.
    - For each `alias` in `node.names`: add `alias.name`.
  - `_collect_string_ref(val: str, cli_set: frozenset[str], refs: set[str]) -> None` (CC <= 4):
    - If `len(val) <= _MAX_DOTTED_REF_LEN` and `_DOTTED_IDENT_RE.fullmatch(val)`: add `val`.
    - If `val in cli_set`: add `val`.
  - `_collect_node_refs(node: ast.AST, cli_set: frozenset[str], refs: set[str]) -> None` (CC <= 5):
    - Dispatch `ast.Import` -> `_collect_import_refs`, `ast.ImportFrom` -> `_collect_import_from_refs`, `ast.Constant` (with `isinstance(node.value, str)`) -> `_collect_string_ref`.
- Walk `ast.walk(tree)` calling `_collect_node_refs`, then return `tuple(sorted(refs))`.

---

### 4.5 `find_unreferenced_core_modules(core_module_paths: tuple[str, ...], test_file_paths: tuple[str, ...], all_test_refs: frozenset[str] | set[str], cli_module_map: dict[str, str] | None = None, core_imported_modules: frozenset[str] = frozenset()) -> tuple[RawSignal, ...]` (CC <= 6) *(v2.0)*
- **Validation**:
  - Call `_validate_path_tuple(core_module_paths, "core_module_paths")`.
  - Call `_validate_path_tuple(test_file_paths, "test_file_paths")`.
  - Call `_validate_ref_set(all_test_refs)`.
  - Call `_validate_cli_map(cli_module_map)`.
  - Call `_validate_core_imported_modules(core_imported_modules)`.
- **Backward Compatibility**:
  - `core_imported_modules` defaults to `frozenset()` (optional defaulted parameter, callable either by keyword or as the 5th positional argument). Omitting it produces identical behavior to passing `frozenset()`.
- **Effective References (`v2.0`)**:
  - Compute `effective_refs: frozenset[str] = frozenset(all_test_refs) | core_imported_modules` (works seamlessly whether `all_test_refs` is a `set[str]` or `frozenset[str]`).
  - A core module imported by other core modules (present in `core_imported_modules`) is treated identically to a test-referenced module and is NOT flagged as unreferenced.
- **Helper `_matches_cli_map(dotted: str, effective_refs: frozenset[str], cli_items: tuple[tuple[str, str], ...]) -> bool`** (CC <= 6):
  - Return `True` if any `(entrypoint, target_dotted)` in `cli_items` satisfies:
    `entrypoint in effective_refs` AND (`dotted == target_dotted` OR `target_dotted.startswith(dotted + ".")` OR `dotted.startswith(target_dotted + ".")`).
- **Helper `_is_module_referenced(dotted: str, stem: str, lower_test_paths: tuple[str, ...], effective_refs: frozenset[str], cli_items: tuple[tuple[str, str], ...]) -> bool`** (CC <= 6):
  - Returns `True` if ANY of:
    1. `dotted in effective_refs` or `stem in effective_refs`
    2. Any `ref` in `effective_refs` starts with `dotted + "."` or ends with `"." + stem`
    3. `stem.lower()` appears in any entry of `lower_test_paths`
    4. `_matches_cli_map(dotted, effective_refs, cli_items)`
- **Exempt Entry-Point & Package Marker Files (`v2.0`)**:
  - Skip any `mod` where `not mod.endswith(".py")` or `mod.rsplit("/", 1)[-1] in _EXEMPT_BASENAMES` (`{"__init__.py", "__main__.py"}`).
  - This exempts both top-level `"__main__.py"` and nested `"pkg/__main__.py"` / `"pkg/sub/__main__.py"`, while NOT exempting files that merely contain `"__main__"` as a substring in the filename (e.g. `"pkg/not___main__.py"`) or in a parent directory name (e.g. `"__main__/helper.py"`).
- **Loop**:
  - Precompute `effective_refs = frozenset(all_test_refs) | core_imported_modules`, `lower_test_paths = tuple(p.lower() for p in test_file_paths)`, and `cli_items = tuple(cli_module_map.items()) if cli_module_map else ()`.
  - Iterate `mod` in `core_module_paths` in input order:
    - Skip if `not mod.endswith(".py")` or `mod.rsplit("/", 1)[-1] in _EXEMPT_BASENAMES`.
    - `dotted = mod[:-3].replace("/", ".")`
    - `stem = dotted.rsplit(".", 1)[-1]`
    - If not `_is_module_referenced(dotted, stem, lower_test_paths, effective_refs, cli_items)`, append `RawSignal`:
      - `category = "verification"`
      - `subcategory = "verification.unreferenced_modules"`
      - `scope = "core"`
      - `status = "gap"`
      - `source_ref = mod`
      - `summary = f"Unreferenced core module: {mod} ({dotted})"`
      - `join_keys = (mod, dotted)`
      - `raw_fingerprint_input = f"verification.unreferenced_modules|core|{mod}|{dotted}"`
      - `data = {"module": mod, "dotted": dotted}`
  - Return `tuple(signals)`.

---

## 5. Summary of Cyclomatic Complexity per Function

| Function | Max CC |
|---|---|
| `_validate_rel_path` | 7 |
| `_validate_include_import_details` | 2 |
| `_validate_source_inputs` | 8 |
| `_validate_relative_import_inputs` | 6 |
| `_validate_test_ref_inputs` | 6 |
| `_validate_path_tuple` | 3 |
| `_validate_ref_set` | 5 |
| `_validate_cli_map` | 8 |
| `_validate_core_imported_modules` | 5 |
| `compute_cyclomatic_approx` | 5 |
| `resolve_relative_import` | 6 |
| `_format_func_signature` | 3 |
| `_make_complexity_signal` | 1 |
| `_make_unparseable_non_python_signal` | 3 |
| `_make_syntax_error_signal` | 3 |
| `_inspect_func_node` | 3 |
| `_inspect_class_node` | 5 |
| `_collect_source_import_from` | 6 |
| `_collect_source_import` | 3 |
| `_collect_all_source_imports` | 3 |
| `_collect_from_import_details` | 6 |
| `_collect_all_source_import_details` | 5 |
| `_make_imports_signal` | 2 |
| `_inspect_top_level_body` | 4 |
| `extract_source_signals` | 6 |
| `_collect_import_refs` | 2 |
| `_collect_import_from_refs` | 3 |
| `_collect_string_ref` | 4 |
| `_collect_node_refs` | 5 |
| `extract_test_references` | 4 |
| `_matches_cli_map` | 6 |
| `_is_module_referenced` | 6 |
| `find_unreferenced_core_modules` | 6 |

Every function is strictly `<= 8` (cap `<= 10`).
