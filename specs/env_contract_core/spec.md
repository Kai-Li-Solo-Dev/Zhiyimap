# Unit 4 Spec: `env_contract_core`

- **Language**: Python 3.11+
- **Dependencies**: None (stdlib only: `ast`, `dataclasses`, `re`; zero file/network/subprocess I/O, zero `sha256` hashing, zero `fact_id` generation)
- **Role in Architecture**: Pure environment variable raw-signal extractor across Python source text (via AST, zero comment/string false positives), `.env` / `.env.example` text, and `Dockerfile` text, detecting within-scope conflicts, `core`-vs-`tests` contract conflicts, and fail-closed dynamic lookups.

## Constants & Valid Inputs
- `ALLOWED_SCOPES = frozenset({"core", "tests", "examples", "docs"})` (rejects `"ignored"` via `ValueError`).
- `REQUIRED_SENTINEL = "<REQUIRED>"`
- `DYNAMIC_DEFAULT_SENTINEL = "<DYNAMIC_DEFAULT>"`
- `UNSET_SENTINEL = "<UNSET>"` (for `ARG KEY` without `=default` in Dockerfile or `KEY=` empty value if needed — see exact rules below).

## Data Models (frozen dataclasses)
1. `EnvObservation`:
   - `var: str` — env var name (or `""` when `kind == "unknown_dynamic"` or `"syntax_error"`).
   - `scope: str` — one of `ALLOWED_SCOPES`.
   - `source_ref: str` — `f"{rel_path}:{lineno}"`.
   - `source_kind: str` — `"python"` | `"dotenv"` | `"dockerfile"`.
   - `kind: str` — `"reference"` | `"declaration"` | `"unknown_dynamic"` | `"syntax_error"`.
   - `default_repr: str` — normalized default representation:
     - `os.environ["KEY"]` → `"<REQUIRED>"`
     - `os.getenv("KEY")` or `os.environ.get("KEY")` (no default arg) → `"None"`
     - `os.getenv("KEY", <literal>)` or `os.environ.get("KEY", <literal>)` → `repr(literal)` (e.g. `""` -> `"''"`, `"prod"` -> `"'prod'"`, `None` -> `"None"`, `8080` -> `"8080"`)
     - `os.getenv("KEY", <non-literal expr>)` → `"<DYNAMIC_DEFAULT>"`
     - `.env` `KEY=val` → `repr(unquoted_val)` (e.g. `KEY=` -> `"''"`, `KEY=foo` -> `"'foo'"`)
     - `Dockerfile` `ENV KEY=val` / `ENV KEY val` / `ARG KEY=val` → `repr(unquoted_val)`; `ARG KEY` (no default) → `"<UNSET>"`
     - For `unknown_dynamic` / `syntax_error` → `""`
   - `detail: str` — short context note (e.g. dynamic expression or syntax error message).

2. `RawSignal` (same 9-field schema as Units 2–3, zero `fact_id`, zero `sha256`):
   - `category: str` — always `"env_vars"`
   - `subcategory: str` — `"env_vars.references"` | `"env_vars.conflicts"` | `"env_vars.unknowns"`
   - `scope: str`
   - `status: str` — `"verified"` | `"conflict"` | `"unknown"`
   - `source_ref: str`
   - `summary: str`
   - `join_keys: tuple[str, ...]`
   - `raw_fingerprint_input: str`
   - `data: dict[str, object]`

## Required Pure Functions

1. `extract_env_from_python(rel_path: str, scope: str, content: str) -> tuple[EnvObservation, ...]`
   - **Fail-closed (`ValueError`)**: invalid `rel_path` (empty/whitespace, leading/trailing `/`, `\`, `..`), `scope` not in `ALLOWED_SCOPES`, non-`str` `content`.
   - Uses `ast.parse(content, filename=rel_path)`:
     - On `SyntaxError`: return 1 `EnvObservation(var="", scope=scope, source_ref=f"{rel_path}:{lineno}", source_kind="python", kind="syntax_error", default_repr="", detail=exc.msg)`.
     - Detect:
       - `os.getenv(key[, default])`
       - `os.environ.get(key[, default])`
       - `os.environ[key]` (only when `Subscript` context is `ast.Load` — reading env, NOT `os.environ["X"] = "1"` assignment!)
     - If `key` is a string literal (`ast.Constant` with `isinstance(value, str)` and non-empty): emit `kind="reference"` with normalized `default_repr`.
     - If `key` is NOT a string literal (e.g. variable, f-string, function call): emit `kind="unknown_dynamic"` (fail-closed!).

2. `extract_env_from_dotenv(rel_path: str, scope: str, content: str) -> tuple[EnvObservation, ...]`
   - **Fail-closed (`ValueError`)**: invalid `rel_path`, `scope` not in `ALLOWED_SCOPES`, non-`str` `content`.
   - Line-by-line scan (1-indexed): skip blank lines and lines whose stripped text starts with `#`.
   - Support optional leading `export ` prefix, then `KEY=VALUE` where `KEY` matches `[A-Za-z_][A-Za-z0-9_]*`.
   - Strip matching surrounding single or double quotes from `VALUE` (if unquoted, strip trailing inline `# comment` preceded by whitespace and trim whitespace).
   - Emit `EnvObservation(..., source_kind="dotenv", kind="declaration", default_repr=repr(val))`.

3. `extract_env_from_dockerfile(rel_path: str, scope: str, content: str) -> tuple[EnvObservation, ...]`
   - **Fail-closed (`ValueError`)**: invalid `rel_path`, `scope` not in `ALLOWED_SCOPES`, non-`str` `content`.
   - Line-by-line scan (1-indexed): skip blank lines and `#` comments.
   - Match case-insensitive `ENV` or `ARG` instructions:
     - `ENV KEY=VALUE` (including multiple `KEY=VALUE` pairs on one line if simple) or `ENV KEY VALUE` → `kind="declaration"`, `default_repr=repr(unquoted_val)`.
     - `ARG KEY=VALUE` → `kind="declaration"`, `default_repr=repr(unquoted_val)`.
     - `ARG KEY` (no `=`) → `kind="declaration"`, `default_repr="<UNSET>"`.

4. `build_env_signals(observations: tuple[EnvObservation, ...]) -> tuple[RawSignal, ...]`
   - **Fail-closed (`ValueError`)**: `observations` not a `tuple` of `EnvObservation`.
   - Emits:
     - `env_vars.unknowns` (`status="unknown"`): 1 per observation with `kind in {"unknown_dynamic", "syntax_error"}`.
     - `env_vars.references` (`status="verified"`): grouped by `(scope, var)` across `reference` and `declaration` observations, sorted by `(scope, var)`, with `data={"var": var, "locations": [...], "defaults": sorted_unique_defaults, "source_kinds": sorted_unique_kinds}`.
     - `env_vars.conflicts` (`status="conflict"`):
       - **Within-scope conflict**: for any `(scope, var)` having `len(unique_defaults) > 1` (ignoring `"<UNSET>"` if it's the only other value? Keep it explicit: any `len(unique_defaults) > 1` excluding `"<UNSET>"`, or specify exact rule clearly in `design.md`!).
       - **Cross-scope `core` vs `tests` conflict**: for any `var` present in BOTH `scope == "core"` and `scope == "tests"` whose non-`<UNSET>` default sets differ (`core_defaults != tests_defaults`), emit 1 `env_vars.conflicts` signal with `scope="core"`, `data={"var": var, "kind": "core_vs_tests", "core_defaults": [...], "tests_defaults": [...], "core_locations": [...], "tests_locations": [...]}`.

- Keep EVERY function strictly at cyclomatic complexity `<= 10`.

## v1.1 Addendum: Shell Script Environment Extraction
- Extend `EnvObservation.source_kind` allowed values to include `"shell"` (`"python"` | `"dotenv"` | `"dockerfile"` | `"shell"`).
- Add constant `SHELL_BUILTIN_VARS = frozenset({"PATH", "HOME", "PWD", "OLDPWD", "USER", "SHELL", "IFS", "LINENO", "BASH_SOURCE", "FUNCNAME", "PIPESTATUS", "RANDOM", "SECONDS", "SHLVL", "TMPDIR", "TERM", "LANG", "LC_ALL", "UID", "EUID", "PPID", "HOSTNAME", "OPTARG", "OPTIND"})`.
- Add pure function `extract_env_from_shell(rel_path: str, scope: str, content: str) -> tuple[EnvObservation, ...]`:
  - **Fail-closed (`ValueError`)**: invalid `rel_path`, `scope` not in `ALLOWED_SCOPES`, non-`str` `content`.
  - Line-by-line scan (1-indexed), skipping blank lines and lines whose stripped text starts with `#`.
  - Strip unquoted trailing `# ...` comments (preceded by whitespace) before scanning tokens.
  - Detect in order on each line:
    1. Indirect/dynamic expansion `${!name}` -> `EnvObservation(var="", scope=scope, source_ref=f"{rel_path}:{lineno}", source_kind="shell", kind="unknown_dynamic", default_repr="", detail=matched_token)`.
    2. `export VAR=VALUE` (where `VAR` matches `[A-Z][A-Z0-9_]+` and `VAR not in SHELL_BUILTIN_VARS`): `kind="declaration"`, `default_repr="<DYNAMIC_DEFAULT>"` if unquoted value contains `$` else `repr(unquoted_value)`.
    3. Parameter expansion with default `${VAR:-DEFAULT}`, `${VAR-DEFAULT}`, `${VAR:=DEFAULT}`, `${VAR=DEFAULT}` (`VAR` matches `[A-Z][A-Z0-9_]+` and `VAR not in SHELL_BUILTIN_VARS`): `kind="reference"`, `default_repr="<DYNAMIC_DEFAULT>"` if default contains `$` else `repr(unquoted_default)`.
    4. Required parameter expansion `${VAR:?MSG}` or `${VAR?MSG}`: `kind="reference"`, `default_repr="<REQUIRED>"`.
    5. Plain read `${VAR}` or `$VAR` (`VAR` matches `[A-Z][A-Z0-9_]+`, `VAR not in SHELL_BUILTIN_VARS`, not already matched in (2)/(3)/(4) at the same span, not escaped as `\$VAR`): `kind="reference"`, `default_repr="None"`.
  - `build_env_signals` treats `source_kind="shell"` identically to `"python"`/`"dotenv"`/`"dockerfile"`, so shared env vars between `.sh` and `.py` in `core` collide deterministically when defaults differ.

## v1.2 Addendum: Bash Local-Variable Filtering & Bare-Read `<UNSET>` Semantics
Update `extract_env_from_shell` to respect Bash semantics cleanly:
1. **Local vs. External Variable Filtering**:
   - Before emitting observations, scan all non-comment lines (after quote-aware comment stripping) to identify pure script-local variables:
     - Match unexported assignments `^\s*(?:local\s+)?([A-Z][A-Z0-9_]+)=(.*)$` (not starting with `export `).
     - Track `exported_vars` (any `VAR` in `export VAR=...` or `export VAR`).
     - A variable `V` is a **pure local variable** if it appears on the LHS of an unexported assignment `V=<rhs>` where `<rhs>` does NOT reference `V` itself (neither `$V` nor `${V` with word boundary) AND `V` is NOT in `exported_vars`.
     - Note: self-defaulting idioms like `ZHIYI_LLAMA_BIN="${ZHIYI_LLAMA_BIN:-llama-server}"` or `WEB_BROWSER_PORT=${WEB_BROWSER_PORT:-19321}` reference `V` on `<rhs>`, so they are NOT local and MUST be kept as external env vars.
     - Pure local variables (e.g. `PORT=8019`, `MODEL=${JUDGE1_MODEL:-}` where `MODEL` is LHS and `JUDGE1_MODEL` is RHS) are excluded from emitted `EnvObservation`s (while `JUDGE1_MODEL` on the RHS is still emitted).
2. **Bare Read Default Representation (`UNSET_SENTINEL`)**:
   - For plain reads `${VAR}` or `$VAR` (Step 5, without `:-`/`-`/`:=`/`=`/`:?`/`?`), emit `default_repr=UNSET_SENTINEL` (`"<UNSET>"`) instead of `"None"`.
   - Because `build_env_signals` already ignores `"<UNSET>"` when checking default conflicts, bare `$VAR` / `${VAR}` records the reference in `env_vars.references` without triggering false default conflicts against `${VAR:-default}` or Python defaults.
   - Explicit default/required/export forms (`${VAR:-default}`, `${VAR-default}`, `${VAR:=default}`, `${VAR=default}`, `${VAR:?msg}`, `${VAR?msg}`, `export VAR=val`) continue to emit their concrete default / `"<REQUIRED>"` / `"<DYNAMIC_DEFAULT>"` and participate in conflict detection.
## v2.0 Addendum — Example/Template Dotenv Placeholder Semantics
- In `extract_env_from_dotenv(rel_path, scope, text)`:
  - Identify template/example dotenv files by basename (case-insensitive): basename ends with `".example"`, `".sample"`, or `".template"` (e.g., `.env.example`, `.env.local.example`, `.env.sample`, `.env.template`).
  - For such template/example dotenv files, when a variable has an **empty value** (e.g., `API_KEY=` or `API_KEY=""` or `API_KEY=''`), emit `default_repr=UNSET_SENTINEL` (`"<UNSET>"`) instead of `"''"`.
  - Rationale: Blank keys in `.env.example` document required/optional variable names for humans rather than declaring an empty-string runtime default; emitting `UNSET_SENTINEL` records the reference in `env_vars.references` without triggering false `''` vs `None` conflicts in `build_env_signals`.
  - Non-empty values in `.env.example` (e.g., `PORT=8080`) still emit their literal `repr(...)` as before, and non-example `.env` files keep existing behavior unchanged.
- Keep AST McCabe `CC <= 8` for every function/helper.
