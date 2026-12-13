# Technical Design: `env_contract_core` (v2.0)

- **Target Module**: `env_contract_core.py` (Python 3.11+, stdlib only: `ast`, `dataclasses`, `re`).
- **Purity Constraints**: Zero file, network, or subprocess I/O; zero `sha256` hashing; zero `fact_id` generation.
- **Complexity Constraint**: Every function/helper MUST have AST McCabe cyclomatic complexity `<= 8` (hard cap `<= 10`).

---

## 1. Public Constants

```python
ALLOWED_SCOPES: frozenset[str] = frozenset({"core", "tests", "examples", "docs"})
REQUIRED_SENTINEL: str = "<REQUIRED>"
DYNAMIC_DEFAULT_SENTINEL: str = "<DYNAMIC_DEFAULT>"
UNSET_SENTINEL: str = "<UNSET>"
SHELL_BUILTIN_VARS: frozenset[str] = frozenset({
    "PATH", "HOME", "PWD", "OLDPWD", "USER", "SHELL", "IFS",
    "LINENO", "BASH_SOURCE", "FUNCNAME", "PIPESTATUS", "RANDOM",
    "SECONDS", "SHLVL", "TMPDIR", "TERM", "LANG", "LC_ALL",
    "UID", "EUID", "PPID", "HOSTNAME", "OPTARG", "OPTIND",
})
```

Internal validation & regex constants:
- `_VALID_KINDS: frozenset[str] = frozenset({"reference", "declaration", "unknown_dynamic", "syntax_error"})`
- `_DOTENV_TEMPLATE_SUFFIXES: tuple[str, ...] = (".example", ".sample", ".template")`
- `_ENV_KEY_RE: re.Pattern[str] = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")`
- `_SHELL_EXPORT_NAME_RE: re.Pattern[str] = re.compile(r"(?:^|[\s;&|])export\s+([A-Z][A-Z0-9_]+)(?==|[\s;&|]|$)")`
- `_SHELL_LOCAL_ASSIGN_RE: re.Pattern[str] = re.compile(r"^(?:local\s+)?([A-Z][A-Z0-9_]+)=(.*)$")`
- `_SHELL_DYNAMIC_RE: re.Pattern[str] = re.compile(r"(?<!\\)\$\{![^}]+\}")`
- `_SHELL_EXPORT_RE: re.Pattern[str] = re.compile(r'(?:^|[\s;&|])export\s+([A-Z][A-Z0-9_]+)=(?:"([^"]*)"|\'([^\']*)\'|([^\s;&|]*))')`
- `_SHELL_DEFAULT_RE: re.Pattern[str] = re.compile(r"(?<!\\)\$\{([A-Z][A-Z0-9_]+)(?::-|-|:=|=)([^}]*)\}")`
- `_SHELL_REQUIRED_RE: re.Pattern[str] = re.compile(r"(?<!\\)\$\{([A-Z][A-Z0-9_]+)(?::\?|\?)([^}]*)\}")`
- `_SHELL_PLAIN_RE: re.Pattern[str] = re.compile(r"(?<!\\)\$(?:\{([A-Z][A-Z0-9_]+)\}|([A-Z][A-Z0-9_]+)(?![A-Za-z0-9_]))")`

---

## 2. Public Data Models (`@dataclass(frozen=True)`)

### `EnvObservation`
```python
@dataclass(frozen=True)
class EnvObservation:
    var: str           # Env var name, or "" when kind in {"unknown_dynamic", "syntax_error"}
    scope: str         # One of ALLOWED_SCOPES
    source_ref: str    # f"{rel_path}:{lineno}"
    source_kind: str   # "python" | "dotenv" | "dockerfile" | "shell"
    kind: str          # "reference" | "declaration" | "unknown_dynamic" | "syntax_error"
    default_repr: str  # Normalized default representation (see rules below), or "" for unknowns
    detail: str        # Context note (dynamic expr / syntax error msg), or "" for normal observations
```

### `RawSignal`
```python
@dataclass(frozen=True)
class RawSignal:
    category: str               # Always "env_vars"
    subcategory: str            # "env_vars.references" | "env_vars.conflicts" | "env_vars.unknowns"
    scope: str                  # One of ALLOWED_SCOPES
    status: str                 # "verified" | "conflict" | "unknown"
    source_ref: str             # Primary f"{rel_path}:{lineno}"
    summary: str                # Deterministic human-readable summary
    join_keys: tuple[str, ...]  # Deterministic join keys
    raw_fingerprint_input: str  # Deterministic pre-hash string (no sha256)
    data: dict[str, object]     # Structured payload
```

---

## 3. Fail-Closed Input Validation (`ValueError`)

All validation failures MUST raise `ValueError` (never `TypeError`).

### `_validate_inputs(rel_path: str, scope: str, content: str) -> None`
Called at the start of `extract_env_from_python`, `extract_env_from_dotenv`, `extract_env_from_dockerfile`, and `extract_env_from_shell`:
1. `rel_path`: raise `ValueError` if:
   - `not isinstance(rel_path, str)`
   - `not rel_path` or `rel_path != rel_path.strip()` (rejects empty, whitespace-only, leading/trailing whitespace)
   - `rel_path.startswith("/")` or `rel_path.endswith("/")`
   - `"\\"` in `rel_path`
   - any segment in `rel_path.split("/")` is `""` (double slash) or `".."`
2. `scope`: raise `ValueError` if `not isinstance(scope, str)` or `scope not in ALLOWED_SCOPES` (rejects `"ignored"`, `""`, `"CORE"`, `None`, etc.).
3. `content`: raise `ValueError` if `not isinstance(content, str)`.

### `_validate_observations(observations: tuple[EnvObservation, ...]) -> None`
Called at the start of `build_env_signals`:
1. Raise `ValueError` if `not isinstance(observations, tuple)` (rejects `list`, `set`, `None`, etc.).
2. For each item `obs` in `observations`:
   - Raise `ValueError` if `not isinstance(obs, EnvObservation)`.
   - Raise `ValueError` if `obs.scope not in ALLOWED_SCOPES`.
   - Raise `ValueError` if `obs.kind not in _VALID_KINDS`.

---

## 4. Public Functions & Exact Parsing Rules

### 4.1 `extract_env_from_python(rel_path: str, scope: str, content: str) -> tuple[EnvObservation, ...]`
1. Validate inputs with `_validate_inputs`.
2. Parse via `ast.parse(content, filename=rel_path)`:
   - On `SyntaxError as exc`:
     - `lineno = exc.lineno if isinstance(exc.lineno, int) and exc.lineno >= 1 else 1`
     - `detail = exc.msg if exc.msg else str(exc)`
     - Return `(EnvObservation(var="", scope=scope, source_ref=f"{rel_path}:{lineno}", source_kind="python", kind="syntax_error", default_repr="", detail=detail),)`.
3. Traverse AST nodes (`ast.walk(tree)`), inspect each node via `_inspect_py_node`, and return collected observations sorted by `(node.lineno, node.col_offset)` for deterministic source order.
4. **Detected AST patterns**:
   - `os.getenv(key[, default])`: `ast.Call` where `func` is `ast.Attribute(value=ast.Name(id="os"), attr="getenv")`.
     - Key: positional arg 0 or keyword arg `"key"`.
     - Default: positional arg 1 or keyword arg `"default"`; if absent, `default_repr = "None"`.
   - `os.environ.get(key[, default])`: `ast.Call` where `func` is `ast.Attribute(value=ast.Attribute(value=ast.Name(id="os"), attr="environ"), attr="get")`.
     - Key: positional arg 0 or keyword arg `"key"`.
     - Default: positional arg 1 or keyword arg `"default"`; if absent, `default_repr = "None"`.
   - `os.environ[key]`: `ast.Subscript` where `value` is `ast.Attribute(value=ast.Name(id="os"), attr="environ")` AND `isinstance(node.ctx, ast.Load)`.
     - **CRITICAL**: Ignore `ast.Store` (e.g. `os.environ["X"] = "1"`) and `ast.Del` (e.g. `del os.environ["X"]`). Emit nothing for store/del writes.
     - Key: `node.slice`.
     - Default: `REQUIRED_SENTINEL` (`"<REQUIRED>"`).
5. **Comments & docstrings**: Automatically ignored by `ast.parse` (zero false positives on `# os.getenv("X")`, docstrings, or plain strings).
6. **Key handling**:
   - If `key_node` is `ast.Constant` with `isinstance(key_node.value, str)` and `key_node.value != ""`:
     - Emit `EnvObservation(var=key_node.value, scope=scope, source_ref=f"{rel_path}:{node.lineno}", source_kind="python", kind="reference", default_repr=default_repr, detail="")`.
   - Otherwise (missing key, empty string `""`, variable, f-string, function call, non-string constant, etc.):
     - Emit `EnvObservation(var="", scope=scope, source_ref=f"{rel_path}:{node.lineno}", source_kind="python", kind="unknown_dynamic", default_repr="", detail=ast.unparse(node))`.
7. **Default normalization (`_normalize_py_default(node: ast.expr) -> str`)**:
   - `ast.Constant` → `repr(node.value)` (e.g. `""` → `"''"`, `"prod"` → `"'prod'"`, `None` → `"None"`, `8080` → `"8080"`, `True` → `"True"`).
   - `ast.UnaryOp` with `isinstance(node.op, ast.USub)` and `isinstance(node.operand, ast.Constant)` and `isinstance(node.operand.value, (int, float))` and `not isinstance(node.operand.value, bool)` → `repr(-node.operand.value)` (e.g. `-1` → `"-1"`).
   - Any other expression (variable, function call, f-string, binary op, attribute, etc.) → `DYNAMIC_DEFAULT_SENTINEL` (`"<DYNAMIC_DEFAULT>"`).

---

### 4.2 `extract_env_from_dotenv(rel_path: str, scope: str, content: str) -> tuple[EnvObservation, ...]`
1. Validate inputs with `_validate_inputs`.
2. **Template/Example Dotenv Detection (`_is_template_dotenv(rel_path: str) -> bool`)** *(v2.0)*:
   - Extract the basename via `rel_path.rsplit("/", 1)[-1].lower()` (safe because `_validate_inputs` forbids `\` and trailing `/`).
   - Return `basename.endswith(_DOTENV_TEMPLATE_SUFFIXES)`, i.e. `True` iff the case-insensitive basename ends with `".example"`, `".sample"`, or `".template"` (e.g., `.env.example`, `config/.env.local.example`, `.env.sample`, `deploy/.env.template`, `CONFIG/.ENV.EXAMPLE`, `.env.Sample`, `.env.TEMPLATE`).
   - Non-template basenames (e.g., `.env`, `config/.env.local`, `.env.prod`, `.env.example.bak`) return `False`.
3. Scan `content.splitlines()` with 1-indexed `lineno`:
   - Strip line; skip if empty or starts with `"#"`.
   - Strip optional leading `export ` prefix matching `^export\s+` (case-sensitive).
   - Require `"="` in line; split on first `"="` into `key_part, val_part`.
   - `key = key_part.strip()`; skip if not `_ENV_KEY_RE.fullmatch(key)`.
   - Parse `val_part` via `_parse_dotenv_value(val_part)`:
     - `val = raw_val.strip()`
     - If `val` matches `^"([^"]*)"(?:\s+#.*)?$` → return group 1 (preserves `#` and whitespace inside double quotes, strips optional trailing `# comment`; `""` yields `""`).
     - If `val` matches `^'([^']*)'(?:\s+#.*)?$` → return group 1 (preserves `#` and whitespace inside single quotes, strips optional trailing `# comment`; `''` yields `""`).
     - Otherwise (unquoted): strip trailing inline comment preceded by whitespace (`re.sub(r"\s+#.*$", "", val).strip()`). Note: `#` without preceding whitespace (e.g. `http://example.com#frag`) is preserved; `KEY=` or `KEY= # comment` yields `""`.
   - Compute `default_repr` via `_dotenv_default_repr(val: str, is_template: bool) -> str` *(v2.0)*:
     - If `is_template and val == ""` → return `UNSET_SENTINEL` (`"<UNSET>"`). Covers `KEY=`, `KEY=""`, `KEY=''`, `export KEY=`, and `KEY= # comment` in `.example`/`.sample`/`.template` files.
     - Otherwise → return `repr(val)`. Non-empty values in template/example dotenv files (e.g. `PORT=8080` → `"'8080'"`, `SPACED=" "` → `"' '"`) and ALL values (including empty values → `"''"`) in regular non-template `.env` files keep existing behavior unchanged.
   - Emit `EnvObservation(var=key, scope=scope, source_ref=f"{rel_path}:{lineno}", source_kind="dotenv", kind="declaration", default_repr=default_repr, detail="")`.

---

### 4.3 `extract_env_from_dockerfile(rel_path: str, scope: str, content: str) -> tuple[EnvObservation, ...]`
1. Validate inputs with `_validate_inputs`.
2. Scan `content.splitlines()` with 1-indexed `lineno`:
   - Strip line; skip if empty or starts with `"#"`.
   - Match case-insensitive instruction: `re.match(r"^(ENV|ARG)\s+(.+)$", line, flags=re.IGNORECASE)`. Skip if no match.
   - `instr = match.group(1).upper()`, `rest = match.group(2).strip()`.
   - **`ARG` handling (`_parse_dockerfile_arg(rest)`)**:
     - If `"="` in `rest`: split on first `"="`; validate key with `_ENV_KEY_RE.fullmatch(key)`; unquote matching surrounding `"` or `'` from stripped value; emit `(key, repr(val))`.
     - Else (no `"="`): validate `rest` with `_ENV_KEY_RE.fullmatch(rest)`; emit `(rest, UNSET_SENTINEL)`.
   - **`ENV` handling (`_parse_dockerfile_env(rest)`)**:
     - **Key=Value form** (when `re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", rest)`):
       - Extract all pairs via `re.finditer(r'([A-Za-z_][A-Za-z0-9_]*)=(?:"([^"]*)"|\'([^\']*)\'|([^\s]*))', rest)`.
       - For each match, `val` is the first non-`None` value group (groups 2, 3, 4; empty `KEY=` yields `""`).
       - Emit `(key, repr(val))` for each pair in left-to-right order.
     - **Legacy space-separated form** (otherwise):
       - Match `re.match(r"^([A-Za-z_][A-Za-z0-9_]*)\s+(.+)$", rest)`.
       - Unquote matching surrounding `"` or `'` from `group(2).strip()`; emit `(key, repr(val))`.
   - Emit `EnvObservation(var=key, scope=scope, source_ref=f"{rel_path}:{lineno}", source_kind="dockerfile", kind="declaration", default_repr=default_repr, detail="")`.

---

### 4.4 `extract_env_from_shell(rel_path: str, scope: str, content: str) -> tuple[EnvObservation, ...]`
1. Validate inputs with `_validate_inputs`.
2. **Pre-cleaning (`_clean_shell_lines(content: str) -> list[tuple[int, str]]`)**:
   - Scan `content.splitlines()` with 1-indexed `lineno`.
   - `stripped = raw_line.strip()`.
   - Skip if `not stripped` or `stripped.startswith("#")`.
   - Run `clean = _strip_shell_comment(stripped)`; keep `(lineno, clean)` if `clean` is non-empty.
3. **Inline Comment Stripping (`_strip_shell_comment(line: str) -> str`)**:
   - Scan characters left-to-right tracking quote state (`""`, `"'"`, or `'"'`) via `_next_quote_state(in_quote, ch, prev == "\\")` (unescaped `'` or `"` toggles matching quote state; quotes inside the other quote type are literal).
   - When `ch == "#"` AND `not in_quote` AND `prev.isspace()`, return `line[:idx].rstrip()`.
   - Preserves `#` inside single/double quotes (e.g. `export NOTE="keep # hash" # comment` → `export NOTE="keep # hash"`) and preserves `#` without preceding whitespace (e.g. `export LINK=https://example.com#frag`).
4. **Pass 1 — Pure Script-Local Variable Identification (`_collect_shell_local_vars(cleaned_lines) -> frozenset[str]`)** *(v1.2)*:
   - Maintain three sets across all cleaned lines: `exported: set[str]`, `self_ref: set[str]`, `non_self: set[str]`.
   - For each `(_, line)` in `cleaned_lines`:
     - **Export tracking**: For every match of `_SHELL_EXPORT_NAME_RE` (`(?:^|[\s;&|])export\s+([A-Z][A-Z0-9_]+)(?==|[\s;&|]|$)`), add `match.group(1)` to `exported` (covers both `export VAR=...` and bare `export VAR`, including chained commands separated by `;`, `&&`, `||`, `|`).
     - **Unexported assignment tracking**: Match `_SHELL_LOCAL_ASSIGN_RE` (`^(?:local\s+)?([A-Z][A-Z0-9_]+)=(.*)$`). Lines starting with `export ` do not match.
     - If matched with `(var, rhs)`:
       - Check `_rhs_references_var(var, rhs)` using `re.search(rf"(?<!\\)\$(?:\{{{re.escape(var)}(?![A-Za-z0-9_])|{re.escape(var)}(?![A-Za-z0-9_]))", rhs)`.
       - If `True` (self-referencing/self-defaulting idiom such as `ZHIYI_LLAMA_BIN="${ZHIYI_LLAMA_BIN:-llama-server}"` or `WEB_BROWSER_PORT=${WEB_BROWSER_PORT:-19321}`), add `var` to `self_ref`.
       - Otherwise (e.g. `PORT=8019`, `local TMP_TAG=abc`, `MODEL=${JUDGE1_MODEL:-}`, or `PORT=${PORT_OVERRIDE:-8080}` where word boundary prevents `PORT_OVERRIDE` from matching `PORT`), add `var` to `non_self`.
   - Return `frozenset(non_self - exported - self_ref)`:
     - Any variable in `local_vars` is a **pure script-local variable** and is excluded from emitted `EnvObservation`s in Pass 2.
     - Self-defaulting variables (in `self_ref`), exported variables (in `exported`), external RHS variables (never on an unexported LHS, e.g. `JUDGE1_MODEL` in `MODEL=${JUDGE1_MODEL:-}`), and `unknown_dynamic` observations (`obs.var == ""`) are NOT in `local_vars` and MUST be kept.
5. **Pass 2 — Priority-Ordered Token Scanning with Shared Span Claiming (`_parse_shell_line(line, scope, source_ref)`)**:
   - Maintain `claimed: list[tuple[int, int]] = []` and `found: list[tuple[int, EnvObservation]] = []` per cleaned line.
   - Helper `_overlaps_any(span, claimed)` returns `True` iff `start < c_end and end > c_start` for any `(c_start, c_end)` in `claimed`.
   - Run the 5 scanners in strict priority order (1 → 2 → 3 → 4 → 5). Every non-overlapping match appends `m.span()` to `claimed` BEFORE checking `SHELL_BUILTIN_VARS` (so builtins matched by rules 2–4 cannot fall through to rule 5).
   - **Rule 1 — Indirect/Dynamic Expansion (`_scan_shell_dynamic`)**:
     - Pattern: `_SHELL_DYNAMIC_RE` (`(?<!\\)\$\{![^}]+\}`). Ignores escaped `\${!...}`.
     - Emit `EnvObservation(var="", scope=scope, source_ref=source_ref, source_kind="shell", kind="unknown_dynamic", default_repr="", detail=m.group(0))`.
   - **Rule 2 — Export Declarations (`_scan_shell_exports`)**:
     - Pattern: `_SHELL_EXPORT_RE` (`(?:^|[\s;&|])export\s+([A-Z][A-Z0-9_]+)=(?:"([^"]*)"|'([^']*)'|([^\s;&|]*))`).
     - Supports single or multiple exports separated by `;`, `&&`, `||`, `|`. Requires uppercase `VAR` matching `[A-Z][A-Z0-9_]+` (length >= 2); ignores lowercase, single-letter, and `export VAR` without `=`.
     - Skip if `_overlaps_any(m.span(), claimed)`; claim `m.span()`; skip if `var in SHELL_BUILTIN_VARS`.
     - Extract unquoted value `val` via `_first_match_group(m, (2, 3, 4))` (empty `export VAR=` yields `""`).
     - `default_repr = DYNAMIC_DEFAULT_SENTINEL if "$" in val else repr(val)`.
     - Because Rule 2 claims the full `export VAR=VALUE` span, any `$OTHER` inside `VALUE` is represented by `DYNAMIC_DEFAULT_SENTINEL` on `VAR` and is NOT re-emitted separately by Rule 5.
     - Emit `EnvObservation(var=var, scope=scope, source_ref=source_ref, source_kind="shell", kind="declaration", default_repr=default_repr, detail="")`.
   - **Rule 3 — Parameter Expansion with Default (`_scan_shell_defaults`)**:
     - Pattern: `_SHELL_DEFAULT_RE` (`(?<!\\)\$\{([A-Z][A-Z0-9_]+)(?::-|-|:=|=)([^}]*)\}`). Ignores escaped `\$`.
     - Covers `${VAR:-DEFAULT}`, `${VAR-DEFAULT}`, `${VAR:=DEFAULT}`, `${VAR=DEFAULT}` (including empty default `${VAR:-}`).
     - Skip if `_overlaps_any(m.span(), claimed)`; claim `m.span()`; skip if `var in SHELL_BUILTIN_VARS`.
     - Normalize default via `_normalize_shell_default(m.group(2))`: unquote matching surrounding `"` or `'` via `_unquote_value(raw_val)`; return `DYNAMIC_DEFAULT_SENTINEL` if `"$" in val` else `repr(val)`.
     - Emit `EnvObservation(var=var, scope=scope, source_ref=source_ref, source_kind="shell", kind="reference", default_repr=default_repr, detail="")`.
   - **Rule 4 — Required Parameter Expansion (`_scan_shell_required`)**:
     - Pattern: `_SHELL_REQUIRED_RE` (`(?<!\\)\$\{([A-Z][A-Z0-9_]+)(?::\?|\?)([^}]*)\}`). Ignores escaped `\$`.
     - Covers `${VAR:?MSG}`, `${VAR?MSG}`, `${VAR:?}`, `${VAR?}`.
     - Skip if `_overlaps_any(m.span(), claimed)`; claim `m.span()`; skip if `var in SHELL_BUILTIN_VARS`.
     - Emit `EnvObservation(var=var, scope=scope, source_ref=source_ref, source_kind="shell", kind="reference", default_repr=REQUIRED_SENTINEL, detail="")`.
   - **Rule 5 — Plain Reads (`_scan_shell_plain`)** *(v1.2 updated)*:
     - Pattern: `_SHELL_PLAIN_RE` (`(?<!\\)\$(?:\{([A-Z][A-Z0-9_]+)\}|([A-Z][A-Z0-9_]+)(?![A-Za-z0-9_]))`).
     - Ignores escaped `\$VAR` and `\${VAR}`, ignores lowercase/single-char vars, and enforces `(?![A-Za-z0-9_])` on unbraced `$VAR` so mixed-case identifiers like `$FOObar` are NOT partially matched as `FOO`.
     - Skip if `_overlaps_any(m.span(), claimed)`; claim `m.span()`; `var = m.group(1) or m.group(2)`; skip if `var in SHELL_BUILTIN_VARS`.
     - Emit `EnvObservation(var=var, scope=scope, source_ref=source_ref, source_kind="shell", kind="reference", default_repr=UNSET_SENTINEL, detail="")`.
6. **Deterministic Line Ordering & Local Filtering**:
   - `_parse_shell_line` sorts `found` by `m.start()` (`key=lambda item: item[0]`) and returns observations in left-to-right source order per line.
   - `extract_env_from_shell` appends `obs` iff `obs.var not in local_vars` and returns `tuple(observations)`.

---

### 4.5 `build_env_signals(observations: tuple[EnvObservation, ...]) -> tuple[RawSignal, ...]`
1. Validate via `_validate_observations(observations)`.
2. Treats `source_kind="shell"` identically to `"python"`, `"dotenv"`, and `"dockerfile"`, so shared env vars across `.sh` and `.py` (or `.env`/`Dockerfile`) merge in `env_vars.references` and collide deterministically in `env_vars.conflicts` when effective defaults differ.
3. Because bare shell reads (`$VAR` / `${VAR}`) and empty placeholder keys in template/example dotenv files (`.env.example`, `.env.sample`, `.env.template`) emit `UNSET_SENTINEL` (`"<UNSET>"`), they are recorded in `env_vars.references` (`data["defaults"]` includes `"<UNSET>"`) without triggering false within-scope or cross-scope conflicts against `os.getenv("KEY")` (`"None"`), `${VAR:-default}`, or other single concrete defaults. Meanwhile, non-empty values in `.env.example` (e.g., `PORT=8080`) and explicit shell defaults/required/export forms still emit concrete `default_repr` values and trigger real conflicts when they disagree with another concrete default (e.g., `os.getenv("PORT", "9000")`).
4. Return `tuple(unknowns + references + within_scope_conflicts + cross_scope_conflicts)`:

#### A. `env_vars.unknowns` (`status="unknown"`)
- One signal per observation with `obs.kind in {"unknown_dynamic", "syntax_error"}`, sorted by `(obs.scope, obs.source_ref, obs.kind, obs.detail)`.
- `category = "env_vars"`, `subcategory = "env_vars.unknowns"`, `scope = obs.scope`, `status = "unknown"`, `source_ref = obs.source_ref`.
- `summary = f"Unknown env {obs.kind} at {obs.source_ref}: {obs.detail}"`
- `join_keys = (f"scope:{obs.scope}", f"source:{obs.source_ref}")`
- `raw_fingerprint_input = f"env_vars.unknowns|{obs.scope}|{obs.source_ref}|{obs.kind}|{obs.detail}"`
- `data = {"kind": obs.kind, "source_kind": obs.source_kind, "source_ref": obs.source_ref, "detail": obs.detail}`

#### B. `env_vars.references` (`status="verified"`)
- Group observations with `obs.kind in {"reference", "declaration"}` by `(obs.scope, obs.var)`, iterated in sorted `(scope, var)` order.
- For each `(scope, var)`:
  - `locations = sorted({obs.source_ref for obs in group})`
  - `defaults = sorted({obs.default_repr for obs in group})` (includes `UNSET_SENTINEL` if present)
  - `source_kinds = sorted({obs.source_kind for obs in group})`
  - `category = "env_vars"`, `subcategory = "env_vars.references"`, `scope = scope`, `status = "verified"`, `source_ref = locations[0]`.
  - `summary = f"Env var {var} in {scope} ({len(locations)} location(s))"`
  - `join_keys = (f"env:{var}", f"scope:{scope}")`
  - `raw_fingerprint_input = f"env_vars.references|{scope}|{var}|{','.join(defaults)}|{','.join(locations)}"`
  - `data = {"var": var, "locations": locations, "defaults": defaults, "source_kinds": source_kinds}`

#### C. `env_vars.conflicts` — Within-Scope (`status="conflict"`)
- **Exact `<UNSET>` rule**: Compute `effective_defaults = sorted({obs.default_repr for obs in group if obs.default_repr != UNSET_SENTINEL})`.
- Emit 1 conflict signal iff `len(effective_defaults) > 1` (so `<UNSET>` never triggers a conflict by itself or against a single concrete default, and is excluded from `data["defaults"]`).
- `category = "env_vars"`, `subcategory = "env_vars.conflicts"`, `scope = scope`, `status = "conflict"`, `source_ref = locations[0]`.
- `summary = f"Within-scope default conflict for {var} in {scope}: {effective_defaults}"`
- `join_keys = (f"env:{var}", f"scope:{scope}", "conflict:within_scope")`
- `raw_fingerprint_input = f"env_vars.conflicts|within_scope|{scope}|{var}|{','.join(effective_defaults)}"`
- `data = {"var": var, "kind": "within_scope", "defaults": effective_defaults, "locations": locations}`

#### D. `env_vars.conflicts` — Cross-Scope `core` vs `tests` (`status="conflict"`)
- For each `var` (sorted) present in BOTH `("core", var)` and `("tests", var)`:
  - `core_defaults = sorted({obs.default_repr for obs in groups[("core", var)] if obs.default_repr != UNSET_SENTINEL})`
  - `tests_defaults = sorted({obs.default_repr for obs in groups[("tests", var)] if obs.default_repr != UNSET_SENTINEL})`
  - `core_locations = sorted({obs.source_ref for obs in groups[("core", var)]})`
  - `tests_locations = sorted({obs.source_ref for obs in groups[("tests", var)]})`
  - **Exact `<UNSET>` rule**: Emit 1 conflict signal iff `core_defaults` is non-empty AND `tests_defaults` is non-empty AND `core_defaults != tests_defaults`.
  - `category = "env_vars"`, `subcategory = "env_vars.conflicts"`, `scope = "core"`, `status = "conflict"`, `source_ref = core_locations[0]`.
  - `summary = f"Cross-scope core vs tests conflict for {var}: core={core_defaults}, tests={tests_defaults}"`
  - `join_keys = (f"env:{var}", "scope:core", "scope:tests", "conflict:core_vs_tests")`
  - `raw_fingerprint_input = f"env_vars.conflicts|core_vs_tests|{var}|{','.join(core_defaults)}|{','.join(tests_defaults)}"`
  - `data = {"var": var, "kind": "core_vs_tests", "core_defaults": core_defaults, "tests_defaults": tests_defaults, "core_locations": core_locations, "tests_locations": tests_locations}`

---

## 5. Helper Decomposition (AST McCabe CC <= 8 Target, Hard Cap <= 10)

Keep every helper small and single-purpose (every function strictly `CC <= 8`, max estimated `CC = 6`):

| Helper | Responsibility | Est. CC |
|---|---|---|
| `_validate_rel_path(rel_path)` | Validate path string, slashes, backslashes, `..` | 6 |
| `_validate_inputs(rel_path, scope, content)` | Call `_validate_rel_path`, validate `scope` and `content` | 4 |
| `_validate_observations(observations)` | Validate tuple type, element types, `scope`, `kind` | 6 |
| `_normalize_py_default(node)` | Normalize `ast.Constant` / negative numeric literal / dynamic | 5 |
| `_extract_call_arg(call, pos, kw_name)` | Retrieve positional or keyword arg from `ast.Call` | 4 |
| `_is_os_getenv(node)` | Match `os.getenv(...)` | 3 |
| `_is_os_environ_get(node)` | Match `os.environ.get(...)` | 4 |
| `_is_os_environ_subscript_load(node)` | Match `os.environ[...]` with `isinstance(node.ctx, ast.Load)` | 4 |
| `_build_py_observation(...)` | Emit `reference` or `unknown_dynamic` from key node | 4 |
| `_inspect_py_node(rel_path, scope, node)` | Dispatch `ast.Call` / `ast.Subscript` to observation builder | 6 |
| `extract_env_from_python(...)` | Validate, `ast.parse`, handle `SyntaxError`, sort results | 5 |
| `_unquote_value(val)` | Strip matching surrounding `"` or `'` | 3 |
| `_first_match_group(match, indices)` | Return first non-`None` regex capture group or `""` | 3 |
| `_is_template_dotenv(rel_path)` | Check if case-insensitive basename ends with `.example`/`.sample`/`.template` | 1 |
| `_dotenv_default_repr(val, is_template)` | Map empty value in template dotenv to `UNSET_SENTINEL`, else `repr(val)` | 2 |
| `_parse_dotenv_value(raw_val)` | Handle quoted (with optional `# comment`) and unquoted values | 4 |
| `_parse_dotenv_line(line)` | Strip `export `, split `KEY=VAL`, validate key | 5 |
| `extract_env_from_dotenv(...)` | Validate, detect template suffix, iterate lines, build `EnvObservation` tuple | 4 |
| `_parse_dockerfile_arg(rest)` | Parse `ARG KEY=VAL` or `ARG KEY` (`<UNSET>`) | 4 |
| `_parse_dockerfile_env(rest)` | Parse `ENV K=V ...` or legacy `ENV K V` | 5 |
| `_parse_dockerfile_line(line)` | Match case-insensitive `ENV`/`ARG` and dispatch | 5 |
| `extract_env_from_dockerfile(...)` | Validate, iterate lines, build `EnvObservation` tuple | 4 |
| `_next_quote_state(in_quote, ch, escaped)` | Advance single/double quote state for comment stripping | 5 |
| `_strip_shell_comment(line)` | Strip unquoted trailing `# ...` preceded by whitespace | 5 |
| `_clean_shell_lines(content)` | Skip blank/`#` lines and strip inline comments once with 1-based line numbers | 5 |
| `_rhs_references_var(var, rhs)` | Check whether `<rhs>` references `$var` or `${var...}` with word boundary | 1 |
| `_collect_shell_local_vars(cleaned_lines)` | Identify pure script-local vars (unexported, non-self-referencing assignments) | 5 |
| `_overlaps_any(span, claimed)` | Return `True` if span overlaps any claimed span | 4 |
| `_normalize_shell_default(raw_val)` | Unquote default and map `$` to `<DYNAMIC_DEFAULT>` | 2 |
| `_scan_shell_dynamic(line, scope, source_ref, claimed)` | Rule 1: scan `${!name}` into `unknown_dynamic` | 2 |
| `_scan_shell_exports(line, scope, source_ref, claimed)` | Rule 2: scan `export VAR=VALUE` skipping builtins | 5 |
| `_scan_shell_defaults(line, scope, source_ref, claimed)` | Rule 3: scan `${VAR:-/ -/ :=/ =DEFAULT}` skipping builtins | 4 |
| `_scan_shell_required(line, scope, source_ref, claimed)` | Rule 4: scan `${VAR:?/ ?MSG}` skipping builtins | 4 |
| `_scan_shell_plain(line, scope, source_ref, claimed)` | Rule 5: scan unclaimed `${VAR}` / `$VAR` skipping builtins, emitting `UNSET_SENTINEL` | 5 |
| `_parse_shell_line(line, scope, source_ref)` | Run rules 1–5 in order on cleaned line, sort by start offset | 2 |
| `extract_env_from_shell(...)` | Validate, clean lines, collect local vars, scan & filter pure locals | 4 |
| `_build_unknown_signals(observations)` | Build sorted `env_vars.unknowns` signals | 3 |
| `_group_valid_observations(observations)` | Group `reference`/`declaration` by `(scope, var)` | 3 |
| `_build_reference_signals(groups)` | Build sorted `env_vars.references` signals | 2 |
| `_build_within_scope_conflicts(groups)` | Detect within-scope conflicts ignoring `<UNSET>` | 4 |
| `_build_cross_scope_conflicts(groups)` | Detect `core`-vs-`tests` conflicts ignoring `<UNSET>` | 5 |
| `build_env_signals(observations)` | Validate and assemble ordered `tuple[RawSignal, ...]` | 2 |
