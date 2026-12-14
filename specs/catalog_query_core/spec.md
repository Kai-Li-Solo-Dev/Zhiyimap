# Unit 9 Spec: `catalog_query_core`

- **Language**: Python 3.11+
- **Dependencies**: None (stdlib only: `json`; zero file/network/subprocess I/O, zero imports of Units 1–8)
- **Role in Architecture**: Pure selective-pull query and rendering engine for the CLI `list`, `get <keys...> [--scope] [--path] [--limit] [--format compact|json]`, and `importers <target> [--scope] [--limit] [--format compact|json]` commands. Consumes the canonical `catalog` dict produced by Unit 8 (`reconcile_core`) so upper-layer AI agents pull only 2–5 targeted subcategories instead of dumping the full catalog.

## Constants & Valid Inputs
- `ALLOWED_SCOPES = frozenset({"core", "tests", "examples", "docs"})`
- `ALLOWED_STATUSES = ("verified", "conflict", "gap", "stale", "unknown")`
- `ALLOWED_FORMATS = frozenset({"compact", "json"})`
- `DEFAULT_LIMIT = 50`

## Catalog Validation Contract (Fail-Closed `ValueError`)
- `catalog` must be a `dict` containing key `"subcategories"` whose value is a `dict` mapping non-empty `str` keys to `list`s of `dict` fact records; otherwise raise `ValueError`.
- `scope`: when not `None`, must be a `str` in `ALLOWED_SCOPES`; otherwise raise `ValueError`.
- `path_prefix`: when not `None`, must be a non-empty non-whitespace `str`; otherwise raise `ValueError`.
- `limit`: must be an `int` (excluding `bool`) and `>= 1`; otherwise raise `ValueError`.
- `fmt`: must be a `str` in `ALLOWED_FORMATS`; otherwise raise `ValueError`.

## Required Pure Functions

1. `list_subcategories(catalog: dict[str, object], *, scope: str | None = None, non_empty_only: bool = False) -> list[dict[str, object]]`
   - **Fail-closed (`ValueError`)**: invalid `catalog`, invalid `scope`, or `non_empty_only` is not `bool`.
   - Iterates over `sorted(catalog["subcategories"].keys())`:
     - Filters facts in that subcategory by `fact.get("scope") == scope` when `scope is not None`.
     - Computes `count` and fixed 5-key `by_status` counts (`verified`, `conflict`, `gap`, `stale`, `unknown`).
     - If `non_empty_only` is `True` and `count == 0`, omit the entry.
   - Returns list of `{"subcategory": subcat, "count": count, "by_status": by_status}`.

2. `query_facts(catalog: dict[str, object], keys: tuple[str, ...] | list[str], *, scope: str | None = None, path_prefix: str | None = None, limit: int = DEFAULT_LIMIT) -> dict[str, object]`
   - **Fail-closed (`ValueError`)**:
     - Invalid `catalog`, `scope`, `path_prefix`, or `limit`.
     - `keys` is not a non-empty `tuple` or `list` of non-empty non-whitespace `str`.
     - Any key in `keys` is NOT present in `catalog["subcategories"]` (fail-closed on unknown subcategory key so typos never silently return empty).
   - Deduplicates `keys` while preserving first-seen order.
   - Collects matching facts across the requested keys in key order, deduplicating by `fact.get("fact_id")` (preserving first occurrence):
     - Scope filter: if `scope is not None`, require `fact.get("scope") == scope`.
     - Path prefix filter: if `path_prefix is not None`, match when `str(fact.get("source_ref", "")).startswith(path_prefix)` OR (isinstance `data` dict and `str(data.get("path", "")).startswith(path_prefix)`).
   - Computes `total_matched = len(matched)`, slices `facts = matched[:limit]`, `returned = len(facts)`, `truncated = total_matched > limit`.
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

3. `render_query_result(result: dict[str, object], *, fmt: str = "compact") -> str`
   - **Fail-closed (`ValueError`)**:
     - `result` is not a `dict` or missing any of `{"keys", "total_matched", "returned", "truncated", "facts"}` (or `facts` is not a `list`, or `keys` is not a `list`/`tuple`), or `fmt` not in `ALLOWED_FORMATS`.
     - Optional `parent_candidates*` keys (v2.1): if present in `result`, validate fail-closed:
       - `parent_candidates`: must be a `list`.
       - `parent_candidates_total`: must be a non-`bool` `int >= 0`.
       - `parent_candidates_returned`: must be a non-`bool` `int >= 0`.
       - `parent_candidates_truncated`: must be a `bool`.
       - Raise `ValueError` on any invalid type or negative count.
       - When `parent_candidates` is present and any of its metadata keys are omitted, safely default `parent_candidates_total` to `len(parent_candidates)`, `parent_candidates_returned` to `len(parent_candidates)`, and `parent_candidates_truncated` to `False`.
   - If `fmt == "json"`: returns `json.dumps(result, indent=2, sort_keys=True, ensure_ascii=False)` (including `parent_candidates*` keys when present).
   - If `fmt == "compact"`:
     - Header line: `f"Query: {', '.join(keys)} | matched={total_matched} returned={returned}"` (append `f" scope={scope}"` if `scope` is set, and `f" path={path_prefix}"` if `path_prefix` is set).
     - One line per fact: `f"- [{fact_id}] ({scope}|{status}) {source_ref}: {summary}"`.
     - If `returned == 0`: single body line `"(no matching facts)"`.
     - If `truncated` is `True`: trailing line `f"... truncated ({total_matched - returned} more; increase --limit or narrow --path)"`.
     - If `parent_candidates` is absent or empty (`[]`): output is byte-for-byte identical to v2.0.
     - If `parent_candidates` is non-empty: append:
       - Header: `f"Parent-package candidates (unconfirmed): matched={pc_total} returned={pc_returned}"`
       - One line per candidate: `f"- [{fact_id}] ({scope}|{status}) {source_ref}: {summary}"`
       - Truncation footer (if `pc_truncated` is `True`): `f"... parent_candidates truncated ({pc_total - pc_returned} more; increase --limit)"`
     - Joined with `"\n"`.

- Keep EVERY function strictly at cyclomatic complexity `<= 8`.

## v1.1 / v2.1 Reverse Import Query (`find_importers`) — Cross-File Resolution in Query Layer
- Pure function `find_importers(catalog: dict[str, object], target: str, *, scope: str | None = None, limit: int = DEFAULT_LIMIT) -> dict[str, object]`:
  - **Fail-closed (`ValueError`)**: invalid `catalog`, `target` is not a non-empty non-whitespace `str`, invalid `scope`, or invalid `limit`.
  - **Target normalization** (unchanged from v2.0):
    - Strip surrounding whitespace and leading `./` or `/`.
    - If it ends with `.py`, strip `.py` and replace `/` with `.`; if the result ends with `.__init__`, strip `.__init__` (bare `__init__.py` yields `""`).
    - Otherwise strip trailing `/` and replace `/` with `.` if `/` is present.
    - If `target_dotted` is empty after normalization, raise `ValueError`.
    - **`src/` layout query behavior**: `_normalize_import_target` does **not** strip `"src."` from `target`. Querying `"lib.m"` or `"lib/m.py"` yields `target_dotted = "lib.m"` (matching Python `from lib import m` against a `src/lib/m.py` catalog entry via `known_modules`), whereas querying `"src/lib/m.py"` yields `target_dotted = "src.lib.m"` (matching imports written against `src.lib.m`).
  - **Deriving `known_modules: frozenset[str]` from `catalog`**:
    - Collect all `.py` `source_ref` strings from `subcategories.get("interfaces.modules", [])` and `subcategories.get("interfaces.imports", [])`.
    - For each valid `.py` path (strip whitespace and leading `./`/`/`, strip `.py` and trailing `.__init__`, skip paths with empty segments or root `__init__.py` where `_strip_py_suffix` yields `""`):
      - Emit the full dotted module name and all of its strict dotted ancestor package prefixes.
      - If the dotted name starts with `"src."` (strict prefix — so `"src/__init__.py"` -> `"src"` is NOT stripped to `""`), also emit the `"src."`-stripped dotted name and all of its strict ancestor prefixes.
  - **Subcategory scan & scope filter**:
    - Scan `catalog["subcategories"].get("interfaces.imports", [])` (if `"interfaces.imports"` is absent, return empty 7-key result cleanly without error).
    - Filter by `scope` when `scope is not None`.
  - **Confirmed direct hits (`facts` / `total_matched`)**:
    - For a multi-segment `target_dotted` (`"." in target_dotted`), let `parent, leaf = target_dotted.rsplit(".", 1)` and `ancestors = _compute_strict_ancestors(target_dotted)`.
    - A scope-matching fact is a confirmed hit if:
      1. **Confirmed Rule 1 (v2.0)**: `data` is a `dict` and `data.get("imports")` is a `list`/`tuple` containing a `str` `imp` where `imp == target_dotted` or `imp.startswith(target_dotted + ".")`; OR
      2. **Confirmed Rule 2 (v2.1 verified `from` submodule)**: `"." in target_dotted`, `target_dotted in known_modules`, `data` is a `dict`, `data.get("from_imports")` is a `dict`, `from_imports.get(parent)` is a `list`/`tuple`, and `leaf in from_imports[parent]`.
    - Deduplicate confirmed hits by non-`None` `fact_id` (preserving first occurrence; facts with missing/`None` `fact_id` are never collapsed).
  - **Unconfirmed candidates (`parent_candidates`)**:
    - Only applicable when `"." in target_dotted` (single-segment targets such as `"os"` have no parent/ancestors and never emit `parent_candidates*` keys).
    - Evaluated over scope-matching facts NOT in the full confirmed set (checked **before** `limit` slicing; deduplicated by non-`None` `fact_id`, preserving first occurrence).
    - A non-confirmed fact (with `dict` `data`) is a candidate if ANY of:
      1. **Candidate Rule 1 (unverified exact-name `from` import — fail-closed for `.so`/ignored/external)**: `from_imports` is a `dict`, `from_imports.get(parent)` is a `list`/`tuple`, and `leaf in from_imports[parent]` (where `target_dotted not in known_modules`).
      2. **Candidate Rule 2 (strict ancestor direct import OR `from grand import pkg`)**:
         - `direct_imports` is a `list`/`tuple` containing any `anc in ancestors`; OR
         - `from_imports` is a `dict` and for some `anc in ancestors` with `"." in anc` (`grand, pkg = anc.rsplit(".", 1)`), `from_imports.get(grand)` is a `list`/`tuple` containing `pkg` (does **not** require `anc in known_modules`, for fail-closed symmetry on external/ignored subpackages).
      3. **Candidate Rule 3 (strict ancestor wildcard import)**: `from_imports` is a `dict` and `"*"` is in `from_imports.get(anc)` (`list`/`tuple`) for any `anc in ancestors`.
      4. **Candidate Rule 4 (legacy v2.0 catalog fallback)**: `"from_imports" not in data` or `data.get("from_imports") is None`, AND `data.get("imports")` is a `list`/`tuple` containing any `anc in ancestors`.
    - **Zero noise for pure symbol imports**: e.g., `from zhiyi.sandbox import SandboxError` (`direct_imports=[]`, `from_imports={"zhiyi.sandbox": ["SandboxError"]}`) when querying `zhiyi.sandbox.backend` matches none of Confirmed Rules 1–2 and none of Candidate Rules 1–4.
  - **Slicing & return shape**:
    - Confirmed hits: `total_matched = len(matched)`, `facts = matched[:limit]`, `returned = len(facts)`, `truncated = total_matched > limit`.
    - `parent_candidates` are **never** counted in `total_matched`.
    - Slice `parent_candidates` independently by `limit`: `pc_sliced = all_pc[:limit]`, `pc_truncated = len(all_pc) > limit`.
    - Return the canonical 7-key query-result dict:
      `{"keys": ["interfaces.imports"], "scope": scope, "path_prefix": target_dotted, "total_matched": total_matched, "returned": returned, "truncated": truncated, "facts": facts}`
    - Include `"parent_candidates": pc_sliced`, `"parent_candidates_total": len(all_pc)`, `"parent_candidates_returned": len(pc_sliced)`, `"parent_candidates_truncated": pc_truncated` **only** when `len(all_pc) > 0` (preserving the exact 7-key v2.0 dict when 0 candidates exist).
