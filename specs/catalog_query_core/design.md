# Unit 9 Technical Design: `catalog_query_core` (v2.1)

- **Module**: `catalog_query_core.py`
- **Python**: 3.11+ (`from __future__ import annotations`)
- **Dependencies**: Python stdlib only (`json`). Zero file, network, or subprocess I/O; zero imports from Units 1–8.
- **Complexity Budget**: Every function and helper MUST stay strictly at `CC <= 8` under the AST McCabe formula:
  `1 + count(If, For, AsyncFor, While, Try, ExceptHandler, With, AsyncWith, IfExp, Match) + sum(max(0, len(values) - 1) for BoolOp)`.

## 1. Public Constants

```python
ALLOWED_SCOPES: frozenset[str] = frozenset({"core", "tests", "examples", "docs"})
ALLOWED_STATUSES: tuple[str, ...] = ("verified", "conflict", "gap", "stale", "unknown")
ALLOWED_FORMATS: frozenset[str] = frozenset({"compact", "json"})
DEFAULT_LIMIT: int = 50
```

Internal constants:

```python
_REQUIRED_RESULT_KEYS: frozenset[str] = frozenset(
    {"keys", "total_matched", "returned", "truncated", "facts"}
)
_IMPORTS_SUBCATEGORY: str = "interfaces.imports"
_MODULES_SUBCATEGORY: str = "interfaces.modules"
```

## 2. Public Function Signatures

```python
def list_subcategories(
    catalog: dict[str, object],
    *,
    scope: str | None = None,
    non_empty_only: bool = False,
) -> list[dict[str, object]]: ...

def query_facts(
    catalog: dict[str, object],
    keys: tuple[str, ...] | list[str],
    *,
    scope: str | None = None,
    path_prefix: str | None = None,
    limit: int = DEFAULT_LIMIT,
) -> dict[str, object]: ...

def find_importers(
    catalog: dict[str, object],
    target: str,
    *,
    scope: str | None = None,
    limit: int = DEFAULT_LIMIT,
) -> dict[str, object]: ...

def render_query_result(
    result: dict[str, object],
    *,
    fmt: str = "compact",
) -> str: ...
```

## 3. Fail-Closed Validation Contracts (All Raise `ValueError`)

Every public function validates all inputs up front and raises `ValueError` on any violation.

1. **`catalog`**:
   - Must be a `dict` containing key `"subcategories"`.
   - `catalog["subcategories"]` must be a `dict`.
   - Every key in `catalog["subcategories"]` must be a `str` with `key.strip() != ""` (non-empty, non-whitespace).
   - Every value in `catalog["subcategories"]` must be a `list`, and every element in that list must be a `dict`.
2. **`scope`**:
   - When `None`: valid (no scope filter).
   - Otherwise: must be a `str` in `ALLOWED_SCOPES`.
3. **`non_empty_only`**:
   - Must satisfy `isinstance(non_empty_only, bool)` (reject `int` like `0`/`1`, `str`, `None`).
4. **`keys`**:
   - Must be a `list` or `tuple` (`isinstance(keys, (list, tuple))` — reject bare `str`, `set`, `dict`, `None`) with `len(keys) > 0`.
   - Every element must be a `str` with `key.strip() != ""`.
   - Every element must exist in `catalog["subcategories"]` (fail-closed on unknown subcategory key so typos never silently return empty).
5. **`path_prefix`**:
   - When `None`: valid (no path filter).
   - Otherwise: must be a `str` with `path_prefix.strip() != ""`. Preserve the exact `path_prefix` string for prefix matching (do not strip).
6. **`target`** (for `find_importers`):
   - Must be a `str` with `target.strip() != ""` (reject `None`, non-`str`, `""`, whitespace-only).
   - After normalization (see Section 4.3), the resulting `target_dotted` must be non-empty; otherwise raise `ValueError` (e.g., `"./"`, `"/"`, `"///"`, `".py"`, `"./.py"`, `"__init__.py"`, `"/__init__.py"`, `"./__init__.py"`).
7. **`limit`**:
   - Must be an `int`, MUST NOT be a `bool` (`not isinstance(limit, bool)`), and must satisfy `limit >= 1`.
8. **`result`** (for `render_query_result`):
   - Must be a `dict`.
   - Must contain all keys in `_REQUIRED_RESULT_KEYS`: `{"keys", "total_matched", "returned", "truncated", "facts"}`.
   - `result["facts"]` must be a `list`.
   - `result["keys"]` must be a `list` or `tuple`.
   - **Optional v2.1 `parent_candidates*` keys**: if present in `result`, validate fail-closed:
     - `"parent_candidates"`: must be a `list` (reject `None`, `tuple`, `dict`, `str`, `int`, etc.).
     - `"parent_candidates_total"`: must be a non-`bool` `int >= 0`.
     - `"parent_candidates_returned"`: must be a non-`bool` `int >= 0`.
     - `"parent_candidates_truncated"`: must be a `bool`.
     - Any violation raises `ValueError`. Omitted optional keys are permitted and safely defaulted during rendering.
9. **`fmt`**:
   - Must be a `str` in `ALLOWED_FORMATS`.

## 4. Behavioral Specifications

### 4.1 `list_subcategories`
- Validates `catalog`, `scope`, and `non_empty_only`.
- Iterates over `sorted(subcategories.keys())` (lexicographical order).
- For each subcategory:
  - Initializes `by_status = {status: 0 for status in ALLOWED_STATUSES}` (always all 5 keys: `"verified"`, `"conflict"`, `"gap"`, `"stale"`, `"unknown"`).
  - Iterates over facts in `subcategories[subcat]`:
    - If `scope is not None` and `fact.get("scope") != scope`: skip.
    - Increments `count`.
    - Reads `status = fact.get("status")`. If `isinstance(status, str)` and `status in by_status`, increments `by_status[status]`; otherwise increments `by_status["unknown"]`. This guarantees `sum(by_status.values()) == count`.
  - If `non_empty_only` is `True` and `count == 0`, omits this subcategory from the returned list.
  - Otherwise appends `{"subcategory": subcat, "count": count, "by_status": by_status}`.
- Returns `[]` when `catalog["subcategories"]` is empty or all entries are omitted.

### 4.2 `query_facts`
- Validates `catalog`, `scope`, `path_prefix`, `limit`, and `keys`.
- Deduplicates `keys` into `unique_keys: list[str]` while preserving first-seen order (never re-sorts `keys`).
- Does not mutate caller-provided `catalog` or `keys`.
- Iterates over `unique_keys` in order, and over each subcategory's fact list in order:
  - **Scope filter**: when `scope is not None`, requires `fact.get("scope") == scope`.
  - **Path prefix filter**: when `path_prefix is not None`, matches if either:
    1. `source_ref = fact.get("source_ref")` is not `None` and `str(source_ref).startswith(path_prefix)`, OR
    2. `data = fact.get("data")` is a `dict`, `data_path = data.get("path")` is not `None`, and `str(data_path).startswith(path_prefix)`.
    Non-dict `data` values (e.g., `None`, `list`, `str`) are safely ignored (do not raise).
  - **Fact deduplication**: deduplicates matching facts by `fact_id = fact.get("fact_id")` across routing views, multiple subcategories, and duplicate entries within a subcategory, preserving the first occurrence. If `fact_id is None` (missing/`None`), do not collapse distinct facts together.
- Computes:
  - `total_matched = len(matched)`
  - `facts = matched[:limit]`
  - `returned = len(facts)`
  - `truncated = total_matched > limit`
- Returns:
  ```python
  {
      "keys": unique_keys,
      "scope": scope,
      "path_prefix": path_prefix,
      "total_matched": total_matched,
      "returned": returned,
      "truncated": truncated,
      "facts": facts,
  }
  ```

### 4.3 `find_importers` (v2.1 — Cross-File Resolution in Query Layer)
- Validates `catalog`, `target`, `scope`, and `limit` up front (all fail-closed with `ValueError`).
- Does not mutate caller-provided `catalog`.
- **Target normalization (`_normalize_import_target`, unchanged from v2.0)**:
  1. Strip surrounding whitespace: `cleaned = target.strip()`.
  2. Strip all leading `"./"` and `"/"` prefixes repeatedly (e.g., `"./aider/exceptions.py"` -> `"aider/exceptions.py"`, `"/aider/exceptions.py"` -> `"aider/exceptions.py"`, `"././aider/exceptions.py"` -> `"aider/exceptions.py"`).
  3. If `cleaned.endswith(".py")`:
     - Strip trailing `".py"` and replace `"/"` with `"."`.
     - If the result ends with `".__init__"`, strip `".__init__"` (e.g., `"aider/coders/__init__.py"` -> `"aider.coders"`).
     - Else if the result equals `"__init__"`, treat as empty `""` (root `__init__.py` has no module name).
  4. Otherwise (does not end with `".py"`):
     - Strip any trailing `"/"` and replace `"/"` with `"."` (e.g., `"aider/exceptions"` or `"aider/exceptions/"` -> `"aider.exceptions"`; `"aider.exceptions"` -> `"aider.exceptions"`).
  5. If the normalized `target_dotted` is empty `""`, raise `ValueError`.
  6. **`src/` layout query behavior**: `_normalize_import_target` does **not** strip `"src."` from `target`. For a `src/`-layout repo containing `src/lib/m.py`, querying `"lib.m"` or `"lib/m.py"` normalizes to `"lib.m"`, which is present in `known_modules` and confirms `from lib import m`; querying `"src/lib/m.py"` normalizes to `"src.lib.m"`, which matches imports referencing `src.lib.m` (or `from src.lib import m`), not `from lib import m`.
- **Deriving `known_modules: frozenset[str]` (`_derive_known_modules`)**:
  - Scans `subcategories.get("interfaces.modules", [])` and `subcategories.get("interfaces.imports", [])`.
  - For each fact, inspects `source_ref = fact.get("source_ref")`:
    - Skip non-`str` values or paths that do not end with `".py"` after stripping whitespace and leading `"./"` / `"/"`.
    - Compute `dotted = _strip_py_suffix(cleaned)`.
    - Skip if `dotted == ""` (e.g., root `__init__.py` or `.py`) or `"" in dotted.split(".")` (paths with empty segments such as `"a//b.py"` or `"a/.py"`).
    - Emit `dotted` and all of its strict dotted ancestor package prefixes via `_compute_strict_ancestors(dotted)`.
    - If `dotted.startswith("src.")` (strict prefix so `"src/__init__.py"` -> `"src"` is NOT stripped to `""`): emit `dotted[4:]` and all of its strict dotted ancestor package prefixes.
- **Strict ancestors (`_compute_strict_ancestors`)**:
  - Splits `dotted` on `"."`. If `len(parts) <= 1`, returns `()`.
  - Otherwise returns `tuple(".".join(parts[:i]) for i in range(1, len(parts)))` (e.g., `"zhiyi.sandbox.backend"` -> `("zhiyi", "zhiyi.sandbox")`).
- **Subcategory lookup**:
  - Reads `import_facts = subcategories.get("interfaces.imports", [])`.
  - If `"interfaces.imports"` is absent from `catalog["subcategories"]`, returns an empty 7-key canonical query-result dict cleanly without raising an error.
- **Pass 1 — Confirmed direct hits (`_collect_importers`)**:
  - Iterates over `import_facts` in order, filtering by `scope` when `scope is not None`.
  - A fact is a confirmed hit (`_is_confirmed_importer`) if:
    - **Confirmed Rule 1 (v2.0)**: `_fact_imports_target(fact, target_dotted)` — `data` is a `dict` and `data.get("imports")` is a `list`/`tuple` containing a `str` `imp` where `imp == target_dotted` or `imp.startswith(target_dotted + ".")` (dotted segment boundary preserved; sibling `"aider.exceptions_extra"` does not match `"aider.exceptions"`).
    - **Confirmed Rule 2 (v2.1 verified `from` submodule)**: `"." in target_dotted`, `target_dotted in known_modules`, `data` is a `dict`, `data.get("from_imports")` is a `dict`, `from_imports.get(parent)` is a `list`/`tuple` (bare `str` ignored), and `leaf in from_imports[parent]` (where `parent, leaf = target_dotted.rsplit(".", 1)`).
  - Deduplicates confirmed hits by non-`None` `fact_id` (preserving first occurrence; facts with missing/`None` `fact_id` are never collapsed).
  - Records `confirmed_ids` (all non-`None` `fact_id`s in the full confirmed set) and `confirmed_obj_ids` (`id(fact)` for every confirmed fact) **before** `limit` slicing.
- **Pass 2 — Unconfirmed candidates (`_collect_parent_candidates`)**:
  - Returns `[]` immediately when `"." not in target_dotted` (single-segment targets like `"os"` have no parent or strict ancestors).
  - Iterates over `import_facts` in order, filtering by `scope` when `scope is not None`.
  - Excludes any fact already in the full confirmed set (`id(fact) in confirmed_obj_ids` or `fact_id is not None and fact_id in confirmed_ids`), checked **before** `limit` slicing so truncated confirmed hits never leak into `parent_candidates`.
  - For each remaining fact with `dict` `data`, matches (`_is_parent_candidate`) if ANY of:
    1. **Candidate Rule 1 (unverified exact-name `from` import — fail-closed for `.so`/ignored/external)**: `from_imports` is a `dict`, `from_imports.get(parent)` is a `list`/`tuple`, and `leaf in from_imports[parent]` (since confirmed hits were excluded, `target_dotted not in known_modules`).
    2. **Candidate Rule 2 (strict ancestor direct import OR `from grand import pkg`)**:
       - `direct_imports = data.get("direct_imports")` is a `list`/`tuple` containing any `anc in ancestors`; OR
       - `from_imports` is a `dict` and for some `anc in ancestors` with `"." in anc` (`grand, pkg = anc.rsplit(".", 1)`), `from_imports.get(grand)` is a `list`/`tuple` containing `pkg` (does **not** require `anc in known_modules`, preserving fail-closed symmetry for external/ignored subpackages).
    3. **Candidate Rule 3 (strict ancestor wildcard import)**: `from_imports` is a `dict` and `"*"` is in `from_imports.get(anc)` (`list`/`tuple`) for any `anc in ancestors`.
    4. **Candidate Rule 4 (legacy v2.0 catalog fallback)**: `"from_imports" not in data` or `data.get("from_imports") is None`, AND `data.get("imports")` is a `list`/`tuple` containing any `anc in ancestors`.
  - Deduplicates candidates by non-`None` `fact_id` (preserving first occurrence; facts with missing/`None` `fact_id` are never collapsed).
  - Non-dict `data`, missing/malformed `imports`/`direct_imports`/`from_imports`, and non-`str` entries are safely ignored (never raise).
  - **Zero noise for pure symbol imports**: e.g., `from zhiyi.sandbox import SandboxError` (`direct_imports=[]`, `from_imports={"zhiyi.sandbox": ["SandboxError"]}`) when querying `zhiyi.sandbox.backend` matches none of Confirmed Rules 1–2 and none of Candidate Rules 1–4.
- **Slicing & return shape**:
  - Confirmed hits: `total_matched = len(matched)`, `facts = matched[:limit]`, `returned = len(facts)`, `truncated = total_matched > limit`.
  - Base 7-key dict:
    ```python
    {
        "keys": ["interfaces.imports"],
        "scope": scope,
        "path_prefix": target_dotted,
        "total_matched": total_matched,
        "returned": returned,
        "truncated": truncated,
        "facts": facts,
    }
    ```
  - When `len(all_pc) > 0`: slice `pc_sliced = all_pc[:limit]` and add:
    ```python
    {
        "parent_candidates": pc_sliced,
        "parent_candidates_total": len(all_pc),
        "parent_candidates_returned": len(pc_sliced),
        "parent_candidates_truncated": len(all_pc) > limit,
    }
    ```
  - When `len(all_pc) == 0`: omit all 4 `parent_candidates*` keys (preserving the exact 7-key v2.0 dict).
  - `parent_candidates` are **never** counted in `total_matched`.

### 4.4 `render_query_result`
- Validates `result` (including optional `parent_candidates*` keys) and `fmt`.
- **`fmt == "json"`**:
  - Returns `json.dumps(result, indent=2, sort_keys=True, ensure_ascii=False)`.
- **`fmt == "compact"`**:
  - **Header line**:
    - Base: `f"Query: {', '.join(str(k) for k in result['keys'])} | matched={result['total_matched']} returned={result['returned']}"`
    - If `result.get("scope")` is truthy (non-`None`, non-empty): append `f" scope={scope}"`.
    - If `result.get("path_prefix")` is truthy (non-`None`, non-empty): append `f" path={path_prefix}"`.
    - Ordering: `scope=...` always precedes `path=...` when both are set.
  - **Body lines**:
    - If `result["returned"] == 0`: single body line `"(no matching facts)"`.
    - Otherwise, one line per fact in `result["facts"]`:
      `f"- [{fact_id}] ({scope}|{status}) {source_ref}: {summary}"`
      using defaults `fact.get("fact_id", "")`, `fact.get("scope", "")`, `fact.get("status", "unknown")`, `fact.get("source_ref", "")`, `fact.get("summary", "")`.
  - **Main truncation footer**:
    - If `result["truncated"]` is truthy (`True`): append trailing line:
      `f"... truncated ({result['total_matched'] - result['returned']} more; increase --limit or narrow --path)"`
  - **Optional `parent_candidates` section (v2.1)**:
    - If `result.get("parent_candidates")` is absent or empty (`[]`): append nothing (byte-for-byte identical to v2.0).
    - Otherwise (`pc = result["parent_candidates"]` is non-empty):
      - Default omitted metadata safely:
        - `pc_total = result.get("parent_candidates_total", len(pc))`
        - `pc_returned = result.get("parent_candidates_returned", len(pc))`
        - `pc_truncated = result.get("parent_candidates_truncated", False)`
      - Append header: `f"Parent-package candidates (unconfirmed): matched={pc_total} returned={pc_returned}"`
      - Append one line per candidate fact via `_format_fact_line(fact)`.
      - If `pc_truncated`: append `f"... parent_candidates truncated ({pc_total - pc_returned} more; increase --limit)"`.
  - Join all lines with `"\n"` (no trailing newline).

## 5. Helper Decomposition & Cyclomatic Complexity Budget

All functions stay strictly at `CC <= 7` (within the `CC <= 8` budget):

| Function | Responsibility | Max AST CC |
|---|---|---|
| `_validate_subcategory_entry(subcat, facts)` | Validate one `(subcat, facts)` pair (`str.strip()`, `list` of `dict`) | 6 |
| `_validate_catalog(catalog)` | Validate `catalog` dict and `"subcategories"` mapping via `_validate_subcategory_entry` | 5 |
| `_validate_scope(scope)` | Validate `None` or `str in ALLOWED_SCOPES` | 4 |
| `_validate_path_prefix(path_prefix)` | Validate `None` or non-empty non-whitespace `str` | 4 |
| `_validate_limit(limit)` | Validate `int` (excluding `bool`) and `>= 1` | 4 |
| `_validate_format(fmt)` | Validate `str in ALLOWED_FORMATS` | 3 |
| `_validate_single_key(key, subcategories)` | Validate non-empty `str` key and membership in `subcategories` | 4 |
| `_validate_and_dedupe_keys(keys, subcategories)` | Validate non-empty `list`/`tuple`, call `_validate_single_key`, dedupe in order | 5 |
| `_summarize_subcategory(subcat, facts, scope)` | Filter by scope, count facts and 5-key `by_status` | 6 |
| `list_subcategories(catalog, *, scope=None, non_empty_only=False)` | Validate inputs, iterate sorted subcategories, apply `non_empty_only` | 5 |
| `_matches_path_prefix(fact, path_prefix)` | Check `source_ref` or `data["path"]` prefix match safely | 6 |
| `_fact_matches(fact, scope, path_prefix)` | Combine scope and path prefix predicates | 5 |
| `_append_unique_fact(fact, seen_ids, matched)` | Append fact if `fact_id` is `None` or unseen, recording non-`None` `fact_id` | 3 |
| `_collect_matching_facts(subcategories, unique_keys, scope, path_prefix)` | Collect matching facts across keys via `_append_unique_fact` | 5 |
| `query_facts(catalog, keys, *, scope=None, path_prefix=None, limit=DEFAULT_LIMIT)` | Validate inputs, collect, slice, build result dict | 1 |
| `_strip_leading_path_prefix(raw)` | Repeatedly strip leading `./` and `/` prefixes | 4 |
| `_strip_py_suffix(cleaned)` | Strip `.py`, convert `/` to `.`, strip `.__init__` (or bare `__init__` -> `""`) | 3 |
| `_normalize_import_target(target)` | Validate non-empty `str` target and normalize to non-empty `target_dotted` | 5 |
| `_compute_strict_ancestors(dotted)` | Return tuple of all strict dotted ancestor prefixes (`"a.b.c"` -> `("a", "a.b")`) | 2 |
| `_add_module_and_ancestors(dotted, known)` | Add `dotted` and all strict ancestors to `known` set | 1 |
| `_source_ref_to_module(source_ref)` | Convert valid `.py` `source_ref` to dotted module name (skip empty segments / root `__init__.py`) | 5 |
| `_derive_known_modules(subcategories)` | Derive `frozenset[str]` from `interfaces.modules` and `interfaces.imports` (including strict `"src."`-stripped names + ancestors) | 5 |
| `_import_matches(imp, target_dotted, prefix)` | Return `True` if `imp` is `str` matching `target_dotted` or `prefix` | 3 |
| `_fact_imports_target(fact, target_dotted)` | Safely inspect `data["imports"]` (`list`/`tuple`) and test via `_import_matches` | 5 |
| `_from_imports_has(data, base, name)` | Safely check `name in data["from_imports"][base]` (`dict` of `list`/`tuple`) | 3 |
| `_has_any_in_seq(seq, targets)` | Safely check if `seq` (`list`/`tuple`) contains any `str` in `targets` | 4 |
| `_is_confirmed_importer(fact, target_dotted, known_modules)` | Confirmed Rules 1–2 (v2.0 `imports` match OR verified `from_imports` submodule in `known_modules`) | 5 |
| `_matches_ancestor_direct_or_from(data, ancestors)` | Candidate Rule 2 (`direct_imports` ancestor OR `from grand import pkg` without requiring `known_modules`) | 5 |
| `_matches_ancestor_wildcard(data, ancestors)` | Candidate Rule 3 (`"*"` in `from_imports[anc]` for any strict ancestor) | 3 |
| `_is_parent_candidate(fact, target_dotted, ancestors)` | Candidate Rules 1–4 (`from` exact leaf, ancestor direct/`from`, ancestor wildcard, legacy v2.0 fallback) | 7 |
| `_is_already_confirmed(fact, confirmed_ids, confirmed_obj_ids)` | Check if fact belongs to full confirmed set (by object identity or non-`None` `fact_id`) | 3 |
| `_collect_importers(facts, target_dotted, scope, known_modules)` | Collect confirmed hits and track full confirmed IDs/object IDs before slicing | 5 |
| `_collect_parent_candidates(facts, target_dotted, scope, confirmed_ids, confirmed_obj_ids)` | Collect unconfirmed candidates for multi-segment targets, excluding full confirmed set, deduping by `fact_id` | 6 |
| `find_importers(catalog, target, *, scope=None, limit=DEFAULT_LIMIT)` | Validate inputs, derive `known_modules`, collect confirmed & candidates, slice independently, build result dict | 2 |
| `_validate_non_negative_int(value, name)` | Validate non-`bool` `int >= 0` | 4 |
| `_validate_parent_candidates_fields(result)` | Fail-closed validate optional `parent_candidates*` keys when present | 7 |
| `_validate_query_result(result)` | Validate `result` dict, required keys, `facts` list, `keys` sequence, and optional `parent_candidates*` fields | 5 |
| `_render_compact_header(result)` | Build compact header with optional `scope=` and `path=` | 3 |
| `_format_fact_line(fact)` | Format a single `- [fact_id] (scope|status) source_ref: summary` line | 1 |
| `_render_parent_candidates_lines(result)` | Format optional unconfirmed `parent_candidates` header, fact lines, and truncation footer | 4 |
| `_render_compact(result)` | Assemble header, body (`(no matching facts)` or fact lines), truncation line, and optional `parent_candidates` block | 4 |
| `render_query_result(result, *, fmt="compact")` | Validate `result`/`fmt` and dispatch to JSON or `_render_compact` | 2 |
