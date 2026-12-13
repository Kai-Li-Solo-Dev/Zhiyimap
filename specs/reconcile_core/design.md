# Technical Design: `reconcile_core.py` (Unit 8, v2.0 — Pure-Fact Reconciliation)

## 1. Overview & Constraints
- **Module path**: `reconcile_core.py`
- **Python version**: 3.11+
- **Allowed imports (stdlib only)**: `collections.defaultdict`, `dataclasses.dataclass`, `dataclasses.replace`, `hashlib`
- **Prohibited**: File I/O, network I/O, subprocesses, third-party packages, imports of Units 1–7.
- **Complexity budget**: Every function and method MUST have AST McCabe cyclomatic complexity `CC <= 8` under:
  ```
  CC = 1 + count(If, For, AsyncFor, While, Try, ExceptHandler, With, AsyncWith, IfExp, Match)
         + sum(max(0, len(node.values) - 1) for node in BoolOp)
  ```
  Note: `BoolOp` nodes (`and` / `or`) inside generator expressions and comprehensions ARE counted by the AST walker; keep boolean conditions inside comprehensions minimal by delegating to small helpers.

---

## 2. Public Constants & Internal Constants

### Public Exports
```python
ALLOWED_SCOPES: frozenset[str] = frozenset({"core", "tests", "examples", "docs"})
ALLOWED_STATUSES: frozenset[str] = frozenset({"verified", "conflict", "gap", "stale", "unknown"})
CATALOG_SCHEMA_VERSION: str = "1.0"
```

### Internal Constants
```python
_REQUIRED_RAW_FIELDS: tuple[str, ...] = (
    "category",
    "subcategory",
    "scope",
    "status",
    "source_ref",
    "summary",
    "join_keys",
    "raw_fingerprint_input",
    "data",
)
_ORDERED_SCOPES: tuple[str, ...] = ("core", "tests", "examples", "docs")
_ORDERED_STATUSES: tuple[str, ...] = ("verified", "conflict", "gap", "stale", "unknown")
_FLAG_STATUSES: frozenset[str] = frozenset({"conflict", "gap", "stale", "unknown"})
_CORE_ARCH_SPEC_SUBCATEGORIES: frozenset[str] = frozenset({"arch_specs.maps", "arch_specs.symbols"})
_SIGNATURE_PREFIXES: tuple[str, ...] = ("async def ", "def ", "class ")
_MISSING: object = object()
```

---

## 3. Data Model: `Fact`

Frozen 10-field dataclass:
```python
@dataclass(frozen=True)
class Fact:
    fact_id: str
    category: str
    subcategory: str
    scope: str
    status: str
    source_ref: str
    summary: str
    fingerprint: str
    join_keys: tuple[str, ...]
    data: dict[str, object]

    def to_dict(self) -> dict[str, object]:
        return {
            "fact_id": self.fact_id,
            "category": self.category,
            "subcategory": self.subcategory,
            "scope": self.scope,
            "status": self.status,
            "source_ref": self.source_ref,
            "summary": self.summary,
            "fingerprint": self.fingerprint,
            "join_keys": list(self.join_keys),
            "data": dict(self.data),
        }
```
- `to_dict()` returns a JSON-serializable `dict` with all 10 field names, `join_keys` converted to `list[str]`, and `data` shallow-copied via `dict(self.data)`.
- **CC**: `Fact.to_dict` = `1`.

---

## 4. Public Function Signatures & Exact Contracts

### 4.1 `compute_fingerprint(raw_fingerprint_input: str) -> str`
- **Validation (fail-closed `ValueError`)**:
  - Reject if `not isinstance(raw_fingerprint_input, str) or not raw_fingerprint_input.strip()`.
- **Behavior**:
  - Do NOT strip `raw_fingerprint_input` before hashing; encode exact string as UTF-8.
  - Return `hashlib.sha256(raw_fingerprint_input.encode("utf-8")).hexdigest()[:12]`.
- **CC**: `3` (1 base + 1 `If` + 1 `BoolOp`).

### 4.2 `normalize_raw_signal(raw: object) -> Fact`
- **Input extraction** (via `_extract_raw_fields`):
  - If `isinstance(raw, dict)`: verify all 9 keys in `_REQUIRED_RAW_FIELDS` are present (`key in raw`); raise `ValueError` if any key is missing.
  - Otherwise (dataclass, `SimpleNamespace`, or any custom object): retrieve each of the 9 attributes via `getattr(raw, key, _MISSING)`; raise `ValueError` if any attribute is `_MISSING`. (Non-object scalars like `None` or `int` will fail attribute lookup and raise `ValueError`, never `AttributeError` or `TypeError`.)
- **Field validation (fail-closed `ValueError`)**:
  - `category`, `subcategory`, `source_ref`, `summary`, `raw_fingerprint_input`: each must be a `str` with `value.strip() != ""`. Preserve original string unmodified (do NOT strip).
  - `scope`: must be a `str` and `scope in ALLOWED_SCOPES`.
  - `status`: must be a `str` and `status in ALLOWED_STATUSES`.
  - `join_keys`: must be a `tuple` or `list` (never `str`, `set`, `dict`, etc.), and every element must satisfy `isinstance(item, str)`. Empty `()` or `[]` is valid and normalizes to `()`.
  - `data`: must satisfy `isinstance(data, dict)`. Store a shallow copy `dict(data)` on `Fact`.
- **Output**:
  - `fingerprint = compute_fingerprint(raw_fingerprint_input)`
  - `fact_id = f"{subcategory}:{fingerprint}"`
  - Return frozen `Fact` with `join_keys=tuple(join_keys)` and `data=dict(data)`.
- **CC**: `2` (delegating to helpers below).

### 4.3 `reconcile_catalog(raw_signals: tuple[object, ...] | list[object], *, repo_name: str = "") -> dict[str, object]`
- **Fail-closed (`ValueError`)**:
  - If `not isinstance(raw_signals, (tuple, list))`: raise `ValueError`.
  - If `not isinstance(repo_name, str)`: raise `ValueError`.
  - Any element in `raw_signals` failing `normalize_raw_signal` propagates `ValueError`.
- **Pipeline**:
  1. Normalize every signal in `raw_signals` via `normalize_raw_signal`.
  2. Deduplicate exact duplicates and disambiguate colliding IDs via `_deduplicate_and_disambiguate`.
  3. Run core-only cross-category reconciliation Rules A, B, and C on the deduplicated/disambiguated upstream facts (Rule C is gated by `_has_core_arch_specs` per v2.0 Pure-Fact Reconciliation).
  4. Ensure synthesized `reconcile.core_gaps` facts have unique `fact_id`s relative to upstream facts via `_assign_unique_gap_ids` (in case an upstream fact already carried an identical `reconcile.core_gaps:<fp>` ID).
  5. Combine `all_facts = sorted(upstream_facts + cross_gaps, key=lambda f: f.fact_id)`.
  6. Build `facts_by_id = {f.fact_id: f.to_dict() for f in all_facts}` (keys sorted lexicographically by `fact_id`).
  7. Build `subcategories` via `_build_subcategories(all_facts, cross_gaps)`.
  8. Build `summary` via `_build_summary(all_facts, subcategories)`.
  9. Return canonical catalog `dict` (Section 7).
- **CC**: `3` (1 base + 2 `If`).

---

## 5. Deduplication & `#2/#3` Collision Disambiguation

Helper `_deduplicate_and_disambiguate(facts: list[Fact]) -> list[Fact]`:
1. Sort input `facts` deterministically by the 5-tuple key:
   ```python
   (f.subcategory, f.scope, f.source_ref, f.fingerprint, f.summary)
   ```
2. Iterate in that sorted order:
   - Exact-duplicate key: `(f.subcategory, f.scope, f.source_ref, f.fingerprint)`.
   - If the exact-duplicate key was already seen, skip this fact (keeping the first in sorted order, i.e., lexicographically smallest `summary`).
   - Otherwise record the exact-duplicate key, increment `count = base_counts.get((f.subcategory, f.fingerprint), 0) + 1`, and assign:
     - `count == 1`: `fact_id = f"{f.subcategory}:{f.fingerprint}"`
     - `count >= 2`: `fact_id = f"{f.subcategory}:{f.fingerprint}#{count}"` (e.g. `#2`, `#3`, ...)
   - Append `replace(f, fact_id=fact_id)` to output list.
- **CC**: `4` (1 base + 1 `For` + 1 `If` + 1 `IfExp`).

Helper `_assign_unique_gap_ids(upstream: list[Fact], cross_gaps: list[Fact]) -> list[Fact]`:
- Collect `used_ids = {f.fact_id for f in upstream}`.
- For each synthesized `gap` sorted by `(gap.fact_id, gap.source_ref)`:
  - If `gap.fact_id` is not in `used_ids`, keep it and add to `used_ids`.
  - Otherwise find the smallest `n >= 2` such that `f"{gap.subcategory}:{gap.fingerprint}#{n}"` is not in `used_ids`, replace `fact_id`, and add to `used_ids`.
- **CC**: `4` (1 base + 1 `For` + 1 `If` + 1 `While`).

---

## 6. Core-Only Cross-Category Reconciliation Rules

All synthesized facts have:
- `category = "reconcile"`
- `subcategory = "reconcile.core_gaps"`
- `scope = "core"`
- `status = "gap"`

All three rules ONLY inspect upstream facts where `fact.scope == "core"`. Non-core facts (`tests`, `examples`, `docs`) are completely ignored by reconciliation rules.

### Shared Helpers
- `_extract_fact_path(fact: Fact) -> str` (`CC = 3`):
  - If `isinstance(fact.data.get("path"), str)` and `fact.data["path"].strip()`: return `fact.data["path"]`.
  - Else: return `fact.source_ref.split(":", 1)[0]`.
- `_extract_int(data: dict[str, object], keys: tuple[str, ...], default: int = 0) -> int` (`CC = 4`):
  - For each `key` in `keys`: read `val = data.get(key)`; if `isinstance(val, int) and not isinstance(val, bool)`, return `val`.
  - Return `default`.
- `_group_core_by_path(facts: list[Fact], subcategory: str) -> dict[str, list[Fact]]` (`CC = 4`):
  - Groups all facts with `fact.scope == "core" and fact.subcategory == subcategory` into `dict[path, list[Fact]]` using `_extract_fact_path(fact)`.
- `_make_gap_fact(kind: str, path: str, summary: str, join_keys: tuple[str, ...], data: dict[str, object]) -> Fact` (`CC = 1`):
  - `raw_fp = f"reconcile.core_gaps|{kind}|{path}"`
  - `fp = compute_fingerprint(raw_fp)`
  - Returns `Fact(fact_id=f"reconcile.core_gaps:{fp}", category="reconcile", subcategory="reconcile.core_gaps", scope="core", status="gap", source_ref=path, summary=summary, fingerprint=fp, join_keys=join_keys, data=data)`.

### Rule A: `hotspot_x_churn` (`_reconcile_hotspot_x_churn`, `CC = 2`)
- **Trigger**: Every `path` in `sorted(set(hotspots_by_path) & set(churn_by_path))` where:
  - `hotspots_by_path = _group_core_by_path(upstream, "hotspots.complexity")`
  - `churn_by_path = _group_core_by_path(upstream, "git.churn")`
  - Always runs on `core` facts regardless of whether `arch_specs.*` facts exist (preserved intact on spec-less repos).
- **Metrics**:
  - `hotspot_count = len(hotspot_facts)`
  - `max_cc = max((_extract_int(f.data, ("cc", "cyclomatic_complexity", "max_cc"), 0) for f in hotspot_facts), default=0)`
  - `commit_count = max((_extract_int(f.data, ("commit_count", "commits", "churn"), 0) for f in churn_facts), default=0)`
  - `evidence_fact_ids = sorted({f.fact_id for f in hotspot_facts} | {f.fact_id for f in churn_facts})`
- **Synthesized `Fact`**:
  - `source_ref = path`
  - `join_keys = (path,)`
  - `raw_fingerprint_input = f"reconcile.core_gaps|hotspot_x_churn|{path}"`
  - `summary = f"Core hotspot with high churn: {path} (hotspots={hotspot_count}, max_cc={max_cc}, commits={commit_count})"`
  - `data = {"kind": "hotspot_x_churn", "path": path, "hotspot_count": hotspot_count, "max_cc": max_cc, "commit_count": commit_count, "evidence_fact_ids": evidence_fact_ids}`

### Rule B: `hotspot_x_unreferenced` (`_reconcile_hotspot_x_unreferenced`, `CC = 2`)
- **Trigger**: Every `path` in `sorted(set(hotspots_by_path) & set(unref_by_path))` where:
  - `hotspots_by_path = _group_core_by_path(upstream, "hotspots.complexity")`
  - `unref_by_path = _group_core_by_path(upstream, "verification.unreferenced_modules")`
  - Always runs on `core` facts regardless of whether `arch_specs.*` facts exist (preserved intact on spec-less repos).
- **Metrics**:
  - `hotspot_count = len(hotspot_facts)`
  - `max_cc = max((_extract_int(f.data, ("cc", "cyclomatic_complexity", "max_cc"), 0) for f in hotspot_facts), default=0)`
  - `evidence_fact_ids = sorted({f.fact_id for f in hotspot_facts} | {f.fact_id for f in unref_facts})`
- **Synthesized `Fact`**:
  - `source_ref = path`
  - `join_keys = (path,)`
  - `raw_fingerprint_input = f"reconcile.core_gaps|hotspot_x_unreferenced|{path}"`
  - `summary = f"Core hotspot in unreferenced module: {path} (hotspots={hotspot_count}, max_cc={max_cc})"`
  - `data = {"kind": "hotspot_x_unreferenced", "path": path, "hotspot_count": hotspot_count, "max_cc": max_cc, "evidence_fact_ids": evidence_fact_ids}`

### Rule C: `spec_x_interface` (`_reconcile_spec_x_interface`, `CC = 4`)
- **Precondition (v2.0 Pure-Fact Reconciliation — Zero False Gaps on Spec-less Repos)**:
  - Check `_has_core_arch_specs(upstream)` (`CC = 4`): returns `True` if and only if at least 1 fact in `upstream` satisfies `fact.scope == "core" and fact.subcategory in _CORE_ARCH_SPEC_SUBCATEGORIES` (`"arch_specs.maps"` or `"arch_specs.symbols"`).
  - If `_has_core_arch_specs(upstream)` is `False` (i.e., NO `core`-scoped `arch_specs.maps` or `arch_specs.symbols` facts exist — including repos with zero `arch_specs.*` facts or repos with only non-core `docs`/`tests`/`examples`-scoped `arch_specs.*` facts), return `[]` immediately so **ZERO** `spec_x_interface` cross-gaps are emitted in `reconcile.core_gaps`.
  - If `_has_core_arch_specs(upstream)` is `True` (at least 1 `core`-scoped `arch_specs.maps` or `arch_specs.symbols` fact exists), proceed with the existing `spec_x_interface` gap detection unchanged (when only `core` `arch_specs.maps` facts exist without `arch_specs.symbols`, `spec_symbols` is empty `set()`, so undocumented `core` `interfaces.public_api` modules still emit `spec_x_interface` gaps).
- **Spec symbol collection** (split into 2 low-CC helpers):
  - `_add_non_empty_strings(target: set[str], items: object) -> None` (`CC = 5`):
    - If `not isinstance(items, (list, tuple, set, frozenset))`: return immediately.
    - For each `item` in `items`: if `isinstance(item, str) and item.strip()`, call `target.add(item)`.
  - `_collect_spec_symbols(facts: list[Fact]) -> set[str]` (`CC = 4`):
    - Across all `facts` where `fact.scope == "core" and fact.subcategory == "arch_specs.symbols"`, call `_add_non_empty_strings(symbols, fact.data.get("symbols"))`.
    - Return `symbols`.
- **Module name collection** (`_collect_module_names_by_path`, `CC = 5`):
  - Across all `core` `interfaces.modules` facts grouped by `path`, inspect `mod = fact.data.get("module")`.
  - If `isinstance(mod, str)` and `mod.strip()`, add `mod` to `modules_by_path[path]`.
- **Signature identifier normalization** (`_extract_signature_ident(sig: str) -> str`, `CC = 3`):
  - Strip surrounding whitespace: `text = sig.strip()`.
  - Check prefixes in `_SIGNATURE_PREFIXES = ("async def ", "def ", "class ")` in order (note `"async def "` MUST be checked before `"def "`): on the first prefix where `text.startswith(prefix)`, slice `text = text[len(prefix):].strip()` and break.
  - Split before `"("` and strip: `return text.split("(", 1)[0].strip()`.
  - Examples: `"def foo(x)"` -> `"foo"`, `"async def bar()"` -> `"bar"`, `"class Baz"` -> `"Baz"`, `"class Qux(Base)"` -> `"Qux"`, `"plain_sym"` -> `"plain_sym"`, `"   "` -> `""`.
- **Public symbol extraction** (split into 3 low-CC helpers):
  - `_extract_scalar_symbol(data: dict[str, object]) -> list[str]` (`CC = 4`):
    - Check keys `("name", "symbol")` in order; return `[val]` for the first value that is a non-empty non-whitespace `str`, else `[]`.
  - `_extract_list_symbols(data: dict[str, object]) -> list[str]` (`CC = 5`):
    - Read `raw_syms = data.get("symbols")`. If `not isinstance(raw_syms, (list, tuple))`, return `[]`.
    - For each `item` in `raw_syms`: if `isinstance(item, str)`, compute `ident = _extract_signature_ident(item)`; if `ident` is non-empty, append `ident`.
    - Return collected identifiers.
  - `_extract_public_symbols(data: dict[str, object]) -> list[str]` (`CC = 1`):
    - Return `_extract_scalar_symbol(data) + _extract_list_symbols(data)`.
- **Evaluation**:
  - Group `core` `interfaces.public_api` facts by `path`.
  - For each `path` in `sorted(api_by_path)`:
    - `sorted_public_symbols = sorted({sym for f in api_facts for sym in _extract_public_symbols(f.data)})`
    - `basename = path.rsplit("/", 1)[-1]`
    - `candidates = {path, basename} | set(sorted_public_symbols) | modules_by_path.get(path, set())`
    - If `not candidates.isdisjoint(spec_symbols)`: skip (matched by `rel_path`, `basename`, dotted `module`, or any public symbol).
    - Otherwise emit 1 synthesized `Fact`:
      - `source_ref = path`
      - `join_keys = (path, *sorted_public_symbols)`
      - `raw_fingerprint_input = f"reconcile.core_gaps|spec_x_interface|{path}"`
      - `evidence_fact_ids = sorted({f.fact_id for f in api_facts})`
      - `summary = f"Core public interface missing from architecture specs: {path} (symbols={len(sorted_public_symbols)})"`
      - `data = {"kind": "spec_x_interface", "path": path, "public_symbols": sorted_public_symbols, "evidence_fact_ids": evidence_fact_ids}`

---

## 7. Canonical Catalog JSON Schema

Returned by `reconcile_catalog(raw_signals, *, repo_name="")`:

```json
{
  "schema_version": "1.0",
  "repo_name": "",
  "summary": {
    "total_facts": 0,
    "by_scope": {"core": 0, "tests": 0, "examples": 0, "docs": 0},
    "by_status": {"verified": 0, "conflict": 0, "gap": 0, "stale": 0, "unknown": 0},
    "core_conflicts": 0,
    "core_gaps": 0,
    "core_cross_gaps": 0,
    "core_stale": 0,
    "core_unknowns": 0,
    "non_core_flags": 0
  },
  "facts_by_id": {
    "<fact_id>": { "...10-field Fact.to_dict()..." }
  },
  "subcategories": {
    "<present_subcategory>": [ { "...Fact.to_dict()..." } ],
    "reconcile.core_conflicts": [],
    "reconcile.core_gaps": [],
    "reconcile.core_stale": [],
    "reconcile.core_unknowns": [],
    "reconcile.non_core_flags": []
  }
}
```

### Exact Field Semantics
- `facts_by_id`: `dict[str, dict[str, object]]` with keys sorted lexicographically by `fact_id`. Contains all deduplicated upstream facts plus all synthesized `reconcile.core_gaps` facts. Every `fact_id` is unique.
- `subcategories`: `dict[str, list[dict[str, object]]]` with keys sorted lexicographically.
  - Every `subcategory` present in `all_facts` is included, with its list sorted by `fact_id`.
  - Five mandatory routing views are ALWAYS present (even when empty `[]`):
    - `"reconcile.core_gaps"`: synthesized cross-category core gap facts (sorted by `fact_id`).
    - `"reconcile.core_conflicts"`: all facts in `all_facts` with `scope == "core"` and `status == "conflict"` (sorted by `fact_id`).
    - `"reconcile.core_stale"`: all facts in `all_facts` with `scope == "core"` and `status == "stale"` (sorted by `fact_id`).
    - `"reconcile.core_unknowns"`: all facts in `all_facts` with `scope == "core"` and `status == "unknown"` (sorted by `fact_id`).
    - `"reconcile.non_core_flags"`: all facts in `all_facts` with `scope != "core"` and `status in {"conflict", "gap", "stale", "unknown"}` (sorted by `fact_id`). Note: non-core `"verified"` facts are NOT included.
- `summary`:
  - `"total_facts"`: `len(all_facts)`
  - `"by_scope"`: fixed 4-key dict `{"core": ..., "tests": ..., "examples": ..., "docs": ...}`
  - `"by_status"`: fixed 5-key dict `{"verified": ..., "conflict": ..., "gap": ..., "stale": ..., "unknown": ...}`
  - `"core_conflicts"`: `len(subcategories["reconcile.core_conflicts"])`
  - `"core_gaps"`: count of all facts in `all_facts` where `scope == "core"` and `status == "gap"` (upstream + synthesized)
  - `"core_cross_gaps"`: `len(subcategories["reconcile.core_gaps"])`
  - `"core_stale"`: `len(subcategories["reconcile.core_stale"])`
  - `"core_unknowns"`: `len(subcategories["reconcile.core_unknowns"])`
  - `"non_core_flags"`: `len(subcategories["reconcile.non_core_flags"])`

---

## 8. Helper Decomposition & Cyclomatic Complexity Verification

| Function | Responsibility | AST McCabe CC |
|---|---|---|
| `Fact.to_dict` | Serialize `Fact` to JSON-safe dict | 1 |
| `compute_fingerprint` | Validate input string and return 12-char sha256 hex | 3 |
| `_extract_from_dict` | Extract 9 required keys from `dict` | 4 |
| `_extract_from_object` | Extract 9 required attributes from object | 3 |
| `_extract_raw_fields` | Dispatch dict vs object extraction | 2 |
| `_validate_non_empty_str` | Validate non-empty non-whitespace `str` | 3 |
| `_validate_choice` | Validate membership in `ALLOWED_SCOPES` / `ALLOWED_STATUSES` | 3 |
| `_validate_join_keys` | Validate `tuple`/`list` of `str`, return `tuple[str, ...]` | 4 |
| `normalize_raw_signal` | Normalize dict/object signal into frozen `Fact` | 2 |
| `_deduplicate_and_disambiguate` | Sort, deduplicate exact dupes, assign `#2`/`#3` suffixes | 4 |
| `_assign_unique_gap_ids` | Ensure synthesized gap IDs never collide with upstream IDs | 4 |
| `_extract_fact_path` | Resolve `data["path"]` or `source_ref.split(":", 1)[0]` | 3 |
| `_extract_int` | Extract first non-bool `int` from candidate keys | 4 |
| `_group_core_by_path` | Group `core` facts of a subcategory by file path | 4 |
| `_make_gap_fact` | Construct a synthesized `reconcile.core_gaps` `Fact` | 1 |
| `_reconcile_hotspot_x_churn` | Execute Rule A (`hotspot_x_churn`) | 2 |
| `_reconcile_hotspot_x_unreferenced` | Execute Rule B (`hotspot_x_unreferenced`) | 2 |
| `_has_core_arch_specs` | Check whether any `core` `arch_specs.maps` or `arch_specs.symbols` fact exists | 4 |
| `_add_non_empty_strings` | Add non-empty non-whitespace strings from a collection to target set | 5 |
| `_collect_spec_symbols` | Collect union of `data["symbols"]` across `core` `arch_specs.symbols` facts | 4 |
| `_extract_signature_ident` | Normalize `"async def "` / `"def "` / `"class "` signature to identifier | 3 |
| `_extract_scalar_symbol` | Extract scalar `name` or `symbol` from `interfaces.public_api` | 4 |
| `_extract_list_symbols` | Extract normalized identifiers from `data["symbols"]` list/tuple | 5 |
| `_extract_public_symbols` | Combine scalar and list public symbols for a fact | 1 |
| `_collect_module_names_by_path` | Map `path -> set[module]` from `interfaces.modules` | 5 |
| `_reconcile_spec_x_interface` | Execute Rule C (`spec_x_interface`) gated by `_has_core_arch_specs` | 4 |
| `_filter_facts` | Filter sorted facts by core/non-core and status set | 5 |
| `_build_subcategories` | Build sorted subcategory map + 5 mandatory routing views | 2 |
| `_build_summary` | Compute 9-field summary dict with fixed scope/status keys | 4 |
| `reconcile_catalog` | Validate top-level args and orchestrate full catalog build | 3 |

Maximum function CC across the entire module is **5** (strictly `<= 8`).
