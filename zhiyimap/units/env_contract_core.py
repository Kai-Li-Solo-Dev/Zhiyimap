"""Pure deterministic environment variable contract extraction and signal builder (v2.0)."""

from __future__ import annotations

import ast
from dataclasses import dataclass
import re

ALLOWED_SCOPES: frozenset[str] = frozenset({"core", "tests", "examples", "docs"})
REQUIRED_SENTINEL: str = "<REQUIRED>"
DYNAMIC_DEFAULT_SENTINEL: str = "<DYNAMIC_DEFAULT>"
UNSET_SENTINEL: str = "<UNSET>"
SHELL_BUILTIN_VARS: frozenset[str] = frozenset(
    {
        "PATH",
        "HOME",
        "PWD",
        "OLDPWD",
        "USER",
        "SHELL",
        "IFS",
        "LINENO",
        "BASH_SOURCE",
        "FUNCNAME",
        "PIPESTATUS",
        "RANDOM",
        "SECONDS",
        "SHLVL",
        "TMPDIR",
        "TERM",
        "LANG",
        "LC_ALL",
        "UID",
        "EUID",
        "PPID",
        "HOSTNAME",
        "OPTARG",
        "OPTIND",
    }
)

_VALID_KINDS: frozenset[str] = frozenset(
    {"reference", "declaration", "unknown_dynamic", "syntax_error"}
)
_DOTENV_TEMPLATE_SUFFIXES: tuple[str, ...] = (".example", ".sample", ".template")
_ENV_KEY_RE: re.Pattern[str] = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_DOTENV_EXPORT_RE: re.Pattern[str] = re.compile(r"^export\s+")
_DOTENV_DQUOTE_RE: re.Pattern[str] = re.compile(r'^"([^"]*)"(?:\s+#.*)?$')
_DOTENV_SQUOTE_RE: re.Pattern[str] = re.compile(r"^'([^']*)'(?:\s+#.*)?$")
_DOTENV_INLINE_COMMENT_RE: re.Pattern[str] = re.compile(r"\s+#.*$")
_DOCKER_INSTR_RE: re.Pattern[str] = re.compile(r"^(ENV|ARG)\s+(.+)$", flags=re.IGNORECASE)
_DOCKER_ENV_KV_START_RE: re.Pattern[str] = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
_DOCKER_ENV_KV_RE: re.Pattern[str] = re.compile(
    r'([A-Za-z_][A-Za-z0-9_]*)=(?:"([^"]*)"|\'([^\']*)\'|([^\s]*))'
)
_DOCKER_ENV_LEGACY_RE: re.Pattern[str] = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\s+(.+)$")

_SHELL_EXPORT_NAME_RE: re.Pattern[str] = re.compile(
    r"(?:^|[\s;&|])export\s+([A-Z][A-Z0-9_]+)(?==|[\s;&|]|$)"
)
_SHELL_LOCAL_ASSIGN_RE: re.Pattern[str] = re.compile(
    r"^(?:local\s+)?([A-Z][A-Z0-9_]+)=(.*)$"
)
_SHELL_DYNAMIC_RE: re.Pattern[str] = re.compile(r"(?<!\\)\$\{![^}]+\}")
_SHELL_EXPORT_RE: re.Pattern[str] = re.compile(
    r'(?:^|[\s;&|])export\s+([A-Z][A-Z0-9_]+)=(?:"([^"]*)"|\'([^\']*)\'|([^\s;&|]*))'
)
_SHELL_DEFAULT_RE: re.Pattern[str] = re.compile(
    r"(?<!\\)\$\{([A-Z][A-Z0-9_]+)(?::-|-|:=|=)([^}]*)\}"
)
_SHELL_REQUIRED_RE: re.Pattern[str] = re.compile(
    r"(?<!\\)\$\{([A-Z][A-Z0-9_]+)(?::\?|\?)([^}]*)\}"
)
_SHELL_PLAIN_RE: re.Pattern[str] = re.compile(
    r"(?<!\\)\$(?:\{([A-Z][A-Z0-9_]+)\}|([A-Z][A-Z0-9_]+)(?![A-Za-z0-9_]))"
)


@dataclass(frozen=True)
class EnvObservation:
    var: str
    scope: str
    source_ref: str
    source_kind: str
    kind: str
    default_repr: str
    detail: str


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


# ---------------------------------------------------------------------------
# Fail-closed validation helpers
# ---------------------------------------------------------------------------


def _validate_rel_path(rel_path: str) -> None:
    if not isinstance(rel_path, str):
        raise ValueError("rel_path must be a string")
    if not rel_path or rel_path != rel_path.strip():
        raise ValueError("rel_path must be non-empty without outer whitespace")
    if rel_path.startswith("/") or rel_path.endswith("/") or "\\" in rel_path:
        raise ValueError("rel_path must be a normalized relative POSIX path")
    for segment in rel_path.split("/"):
        if segment in ("", ".."):
            raise ValueError("rel_path must not contain empty or '..' segments")


def _validate_inputs(rel_path: str, scope: str, content: str) -> None:
    _validate_rel_path(rel_path)
    if not isinstance(scope, str) or scope not in ALLOWED_SCOPES:
        raise ValueError(f"Invalid scope: {scope!r}")
    if not isinstance(content, str):
        raise ValueError("content must be a string")


def _validate_observations(observations: tuple[EnvObservation, ...]) -> None:
    if not isinstance(observations, tuple):
        raise ValueError("observations must be a tuple")
    for obs in observations:
        if not isinstance(obs, EnvObservation):
            raise ValueError("observations elements must be EnvObservation")
        if obs.scope not in ALLOWED_SCOPES:
            raise ValueError(f"Invalid observation scope: {obs.scope!r}")
        if obs.kind not in _VALID_KINDS:
            raise ValueError(f"Invalid observation kind: {obs.kind!r}")


# ---------------------------------------------------------------------------
# Python AST extraction
# ---------------------------------------------------------------------------


def _normalize_py_default(node: ast.expr) -> str:
    if isinstance(node, ast.Constant):
        return repr(node.value)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        operand = node.operand
        if isinstance(operand, ast.Constant) and not isinstance(operand.value, bool):
            if isinstance(operand.value, (int, float)):
                return repr(-operand.value)
    return DYNAMIC_DEFAULT_SENTINEL


def _extract_call_arg(call: ast.Call, pos: int, kw_name: str) -> ast.expr | None:
    if len(call.args) > pos:
        return call.args[pos]
    for kw in call.keywords:
        if kw.arg == kw_name:
            return kw.value
    return None


def _is_os_environ_attr(node: ast.AST) -> bool:
    if not isinstance(node, ast.Attribute) or node.attr != "environ":
        return False
    return isinstance(node.value, ast.Name) and node.value.id == "os"


def _is_os_getenv(node: ast.Call) -> bool:
    func = node.func
    if not isinstance(func, ast.Attribute) or func.attr != "getenv":
        return False
    return isinstance(func.value, ast.Name) and func.value.id == "os"


def _is_os_environ_get(node: ast.Call) -> bool:
    func = node.func
    if not isinstance(func, ast.Attribute) or func.attr != "get":
        return False
    return _is_os_environ_attr(func.value)


def _is_os_environ_subscript_load(node: ast.Subscript) -> bool:
    if not isinstance(node.ctx, ast.Load):
        return False
    return _is_os_environ_attr(node.value)


def _build_py_observation(
    rel_path: str,
    scope: str,
    node: ast.expr,
    key_node: ast.expr | None,
    default_repr: str,
) -> EnvObservation:
    source_ref = f"{rel_path}:{node.lineno}"
    if isinstance(key_node, ast.Constant) and isinstance(key_node.value, str):
        if key_node.value != "":
            return EnvObservation(
                var=key_node.value,
                scope=scope,
                source_ref=source_ref,
                source_kind="python",
                kind="reference",
                default_repr=default_repr,
                detail="",
            )
    return EnvObservation(
        var="",
        scope=scope,
        source_ref=source_ref,
        source_kind="python",
        kind="unknown_dynamic",
        default_repr="",
        detail=ast.unparse(node),
    )


def _inspect_py_node(rel_path: str, scope: str, node: ast.AST) -> EnvObservation | None:
    if isinstance(node, ast.Call):
        if _is_os_getenv(node) or _is_os_environ_get(node):
            key_node = _extract_call_arg(node, 0, "key")
            default_node = _extract_call_arg(node, 1, "default")
            default_repr = (
                "None" if default_node is None else _normalize_py_default(default_node)
            )
            return _build_py_observation(rel_path, scope, node, key_node, default_repr)
    if isinstance(node, ast.Subscript) and _is_os_environ_subscript_load(node):
        return _build_py_observation(rel_path, scope, node, node.slice, REQUIRED_SENTINEL)
    return None


def extract_env_from_python(
    rel_path: str, scope: str, content: str
) -> tuple[EnvObservation, ...]:
    _validate_inputs(rel_path, scope, content)
    try:
        tree = ast.parse(content, filename=rel_path)
    except SyntaxError as exc:
        lineno = exc.lineno if isinstance(exc.lineno, int) and exc.lineno >= 1 else 1
        detail = exc.msg if exc.msg else str(exc)
        return (
            EnvObservation(
                var="",
                scope=scope,
                source_ref=f"{rel_path}:{lineno}",
                source_kind="python",
                kind="syntax_error",
                default_repr="",
                detail=detail,
            ),
        )
    found: list[tuple[int, int, EnvObservation]] = []
    for node in ast.walk(tree):
        obs = _inspect_py_node(rel_path, scope, node)
        if obs is not None:
            found.append((getattr(node, "lineno", 0), getattr(node, "col_offset", 0), obs))
    found.sort(key=lambda item: (item[0], item[1]))
    return tuple(item[2] for item in found)


# ---------------------------------------------------------------------------
# Shared text / quoting helpers
# ---------------------------------------------------------------------------


def _unquote_value(val: str) -> str:
    if len(val) >= 2 and val[0] == val[-1] and val[0] in ('"', "'"):
        return val[1:-1]
    return val


def _first_match_group(match: re.Match[str], indices: tuple[int, ...]) -> str:
    for idx in indices:
        val = match.group(idx)
        if val is not None:
            return val
    return ""


# ---------------------------------------------------------------------------
# Dotenv extraction
# ---------------------------------------------------------------------------


def _is_template_dotenv(rel_path: str) -> bool:
    basename = rel_path.rsplit("/", 1)[-1].lower()
    return basename.endswith(_DOTENV_TEMPLATE_SUFFIXES)


def _dotenv_default_repr(val: str, is_template: bool) -> str:
    if is_template and val == "":
        return UNSET_SENTINEL
    return repr(val)


def _parse_dotenv_value(raw_val: str) -> str:
    val = raw_val.strip()
    dmatch = _DOTENV_DQUOTE_RE.match(val)
    if dmatch is not None:
        return dmatch.group(1)
    smatch = _DOTENV_SQUOTE_RE.match(val)
    if smatch is not None:
        return smatch.group(1)
    return _DOTENV_INLINE_COMMENT_RE.sub("", raw_val).strip()


def _parse_dotenv_line(raw_line: str) -> tuple[str, str] | None:
    line = raw_line.strip()
    if not line or line.startswith("#"):
        return None
    line = _DOTENV_EXPORT_RE.sub("", line)
    if "=" not in line:
        return None
    key_part, val_part = line.split("=", 1)
    key = key_part.strip()
    if not _ENV_KEY_RE.fullmatch(key):
        return None
    return (key, _parse_dotenv_value(val_part))


def extract_env_from_dotenv(
    rel_path: str, scope: str, content: str
) -> tuple[EnvObservation, ...]:
    _validate_inputs(rel_path, scope, content)
    is_template = _is_template_dotenv(rel_path)
    observations: list[EnvObservation] = []
    for lineno, raw_line in enumerate(content.splitlines(), start=1):
        parsed = _parse_dotenv_line(raw_line)
        if parsed is None:
            continue
        key, val = parsed
        observations.append(
            EnvObservation(
                var=key,
                scope=scope,
                source_ref=f"{rel_path}:{lineno}",
                source_kind="dotenv",
                kind="declaration",
                default_repr=_dotenv_default_repr(val, is_template),
                detail="",
            )
        )
    return tuple(observations)


# ---------------------------------------------------------------------------
# Dockerfile extraction
# ---------------------------------------------------------------------------


def _parse_dockerfile_arg(rest: str) -> list[tuple[str, str]]:
    if "=" in rest:
        key_part, val_part = rest.split("=", 1)
        key = key_part.strip()
        if not _ENV_KEY_RE.fullmatch(key):
            return []
        val = _unquote_value(val_part.strip())
        return [(key, repr(val))]
    if _ENV_KEY_RE.fullmatch(rest):
        return [(rest, UNSET_SENTINEL)]
    return []


def _parse_dockerfile_env(rest: str) -> list[tuple[str, str]]:
    if _DOCKER_ENV_KV_START_RE.match(rest):
        pairs: list[tuple[str, str]] = []
        for match in _DOCKER_ENV_KV_RE.finditer(rest):
            val = _first_match_group(match, (2, 3, 4))
            pairs.append((match.group(1), repr(val)))
        return pairs
    legacy = _DOCKER_ENV_LEGACY_RE.match(rest)
    if legacy is not None:
        val = _unquote_value(legacy.group(2).strip())
        return [(legacy.group(1), repr(val))]
    return []


def _parse_dockerfile_line(raw_line: str) -> list[tuple[str, str]]:
    line = raw_line.strip()
    if not line or line.startswith("#"):
        return []
    match = _DOCKER_INSTR_RE.match(line)
    if match is None:
        return []
    instr = match.group(1).upper()
    rest = match.group(2).strip()
    if instr == "ARG":
        return _parse_dockerfile_arg(rest)
    return _parse_dockerfile_env(rest)


def extract_env_from_dockerfile(
    rel_path: str, scope: str, content: str
) -> tuple[EnvObservation, ...]:
    _validate_inputs(rel_path, scope, content)
    observations: list[EnvObservation] = []
    for lineno, raw_line in enumerate(content.splitlines(), start=1):
        for key, default_repr in _parse_dockerfile_line(raw_line):
            observations.append(
                EnvObservation(
                    var=key,
                    scope=scope,
                    source_ref=f"{rel_path}:{lineno}",
                    source_kind="dockerfile",
                    kind="declaration",
                    default_repr=default_repr,
                    detail="",
                )
            )
    return tuple(observations)


# ---------------------------------------------------------------------------
# Shell extraction
# ---------------------------------------------------------------------------


def _next_quote_state(in_quote: str, ch: str, escaped: bool) -> str:
    if escaped:
        return in_quote
    if not in_quote and ch in ("'", '"'):
        return ch
    if in_quote == ch:
        return ""
    return in_quote


def _strip_shell_comment(line: str) -> str:
    in_quote = ""
    prev = ""
    for idx, ch in enumerate(line):
        if ch == "#" and not in_quote and prev.isspace():
            return line[:idx].rstrip()
        in_quote = _next_quote_state(in_quote, ch, prev == "\\")
        prev = ch
    return line


def _clean_shell_lines(content: str) -> list[tuple[int, str]]:
    cleaned: list[tuple[int, str]] = []
    for lineno, raw_line in enumerate(content.splitlines(), start=1):
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        clean = _strip_shell_comment(stripped)
        if clean:
            cleaned.append((lineno, clean))
    return cleaned


def _rhs_references_var(var: str, rhs: str) -> bool:
    escaped = re.escape(var)
    pattern = rf"(?<!\\)\$(?:\{{{escaped}(?![A-Za-z0-9_])|{escaped}(?![A-Za-z0-9_]))"
    return re.search(pattern, rhs) is not None


def _collect_shell_local_vars(cleaned_lines: list[tuple[int, str]]) -> frozenset[str]:
    exported: set[str] = set()
    self_ref: set[str] = set()
    non_self: set[str] = set()
    for _, line in cleaned_lines:
        for match in _SHELL_EXPORT_NAME_RE.finditer(line):
            exported.add(match.group(1))
        assign = _SHELL_LOCAL_ASSIGN_RE.match(line)
        if assign is None:
            continue
        var, rhs = assign.group(1), assign.group(2)
        target = self_ref if _rhs_references_var(var, rhs) else non_self
        target.add(var)
    return frozenset(non_self - exported - self_ref)


def _overlaps_any(span: tuple[int, int], claimed: list[tuple[int, int]]) -> bool:
    start, end = span
    for c_start, c_end in claimed:
        if start < c_end and end > c_start:
            return True
    return False


def _normalize_shell_default(raw_val: str) -> str:
    val = _unquote_value(raw_val)
    return DYNAMIC_DEFAULT_SENTINEL if "$" in val else repr(val)


def _scan_shell_dynamic(
    line: str, scope: str, source_ref: str, claimed: list[tuple[int, int]]
) -> list[tuple[int, EnvObservation]]:
    found: list[tuple[int, EnvObservation]] = []
    for match in _SHELL_DYNAMIC_RE.finditer(line):
        if _overlaps_any(match.span(), claimed):
            continue
        claimed.append(match.span())
        found.append(
            (
                match.start(),
                EnvObservation(
                    var="",
                    scope=scope,
                    source_ref=source_ref,
                    source_kind="shell",
                    kind="unknown_dynamic",
                    default_repr="",
                    detail=match.group(0),
                ),
            )
        )
    return found


def _scan_shell_exports(
    line: str, scope: str, source_ref: str, claimed: list[tuple[int, int]]
) -> list[tuple[int, EnvObservation]]:
    found: list[tuple[int, EnvObservation]] = []
    for match in _SHELL_EXPORT_RE.finditer(line):
        if _overlaps_any(match.span(), claimed):
            continue
        claimed.append(match.span())
        var = match.group(1)
        if var in SHELL_BUILTIN_VARS:
            continue
        val = _first_match_group(match, (2, 3, 4))
        default_repr = DYNAMIC_DEFAULT_SENTINEL if "$" in val else repr(val)
        found.append(
            (
                match.start(),
                EnvObservation(
                    var=var,
                    scope=scope,
                    source_ref=source_ref,
                    source_kind="shell",
                    kind="declaration",
                    default_repr=default_repr,
                    detail="",
                ),
            )
        )
    return found


def _scan_shell_defaults(
    line: str, scope: str, source_ref: str, claimed: list[tuple[int, int]]
) -> list[tuple[int, EnvObservation]]:
    found: list[tuple[int, EnvObservation]] = []
    for match in _SHELL_DEFAULT_RE.finditer(line):
        if _overlaps_any(match.span(), claimed):
            continue
        claimed.append(match.span())
        var = match.group(1)
        if var in SHELL_BUILTIN_VARS:
            continue
        found.append(
            (
                match.start(),
                EnvObservation(
                    var=var,
                    scope=scope,
                    source_ref=source_ref,
                    source_kind="shell",
                    kind="reference",
                    default_repr=_normalize_shell_default(match.group(2)),
                    detail="",
                ),
            )
        )
    return found


def _scan_shell_required(
    line: str, scope: str, source_ref: str, claimed: list[tuple[int, int]]
) -> list[tuple[int, EnvObservation]]:
    found: list[tuple[int, EnvObservation]] = []
    for match in _SHELL_REQUIRED_RE.finditer(line):
        if _overlaps_any(match.span(), claimed):
            continue
        claimed.append(match.span())
        var = match.group(1)
        if var in SHELL_BUILTIN_VARS:
            continue
        found.append(
            (
                match.start(),
                EnvObservation(
                    var=var,
                    scope=scope,
                    source_ref=source_ref,
                    source_kind="shell",
                    kind="reference",
                    default_repr=REQUIRED_SENTINEL,
                    detail="",
                ),
            )
        )
    return found


def _scan_shell_plain(
    line: str, scope: str, source_ref: str, claimed: list[tuple[int, int]]
) -> list[tuple[int, EnvObservation]]:
    found: list[tuple[int, EnvObservation]] = []
    for match in _SHELL_PLAIN_RE.finditer(line):
        if _overlaps_any(match.span(), claimed):
            continue
        claimed.append(match.span())
        var = match.group(1) or match.group(2)
        if var in SHELL_BUILTIN_VARS:
            continue
        found.append(
            (
                match.start(),
                EnvObservation(
                    var=var,
                    scope=scope,
                    source_ref=source_ref,
                    source_kind="shell",
                    kind="reference",
                    default_repr=UNSET_SENTINEL,
                    detail="",
                ),
            )
        )
    return found


def _parse_shell_line(line: str, scope: str, source_ref: str) -> list[EnvObservation]:
    claimed: list[tuple[int, int]] = []
    found: list[tuple[int, EnvObservation]] = []
    found.extend(_scan_shell_dynamic(line, scope, source_ref, claimed))
    found.extend(_scan_shell_exports(line, scope, source_ref, claimed))
    found.extend(_scan_shell_defaults(line, scope, source_ref, claimed))
    found.extend(_scan_shell_required(line, scope, source_ref, claimed))
    found.extend(_scan_shell_plain(line, scope, source_ref, claimed))
    found.sort(key=lambda item: item[0])
    return [item[1] for item in found]


def extract_env_from_shell(
    rel_path: str, scope: str, content: str
) -> tuple[EnvObservation, ...]:
    _validate_inputs(rel_path, scope, content)
    cleaned_lines = _clean_shell_lines(content)
    local_vars = _collect_shell_local_vars(cleaned_lines)
    observations: list[EnvObservation] = []
    for lineno, clean_line in cleaned_lines:
        source_ref = f"{rel_path}:{lineno}"
        for obs in _parse_shell_line(clean_line, scope, source_ref):
            if obs.var not in local_vars:
                observations.append(obs)
    return tuple(observations)


# ---------------------------------------------------------------------------
# Signal aggregation & conflict detection
# ---------------------------------------------------------------------------


def _effective_defaults(group: list[EnvObservation]) -> list[str]:
    return sorted({obs.default_repr for obs in group if obs.default_repr != UNSET_SENTINEL})


def _sorted_locations(group: list[EnvObservation]) -> list[str]:
    return sorted({obs.source_ref for obs in group})


def _build_unknown_signals(observations: tuple[EnvObservation, ...]) -> list[RawSignal]:
    unknown_obs = [
        obs for obs in observations if obs.kind in ("unknown_dynamic", "syntax_error")
    ]
    unknown_obs.sort(key=lambda obs: (obs.scope, obs.source_ref, obs.kind, obs.detail))
    signals: list[RawSignal] = []
    for obs in unknown_obs:
        signals.append(
            RawSignal(
                category="env_vars",
                subcategory="env_vars.unknowns",
                scope=obs.scope,
                status="unknown",
                source_ref=obs.source_ref,
                summary=f"Unknown env {obs.kind} at {obs.source_ref}: {obs.detail}",
                join_keys=(f"scope:{obs.scope}", f"source:{obs.source_ref}"),
                raw_fingerprint_input=(
                    f"env_vars.unknowns|{obs.scope}|{obs.source_ref}|{obs.kind}|{obs.detail}"
                ),
                data={
                    "kind": obs.kind,
                    "source_kind": obs.source_kind,
                    "source_ref": obs.source_ref,
                    "detail": obs.detail,
                },
            )
        )
    return signals


def _group_valid_observations(
    observations: tuple[EnvObservation, ...],
) -> dict[tuple[str, str], list[EnvObservation]]:
    groups: dict[tuple[str, str], list[EnvObservation]] = {}
    for obs in observations:
        if obs.kind in ("reference", "declaration"):
            groups.setdefault((obs.scope, obs.var), []).append(obs)
    return groups


def _build_reference_signals(
    groups: dict[tuple[str, str], list[EnvObservation]],
) -> list[RawSignal]:
    signals: list[RawSignal] = []
    for scope, var in sorted(groups):
        group = groups[(scope, var)]
        locations = _sorted_locations(group)
        defaults = sorted({obs.default_repr for obs in group})
        source_kinds = sorted({obs.source_kind for obs in group})
        signals.append(
            RawSignal(
                category="env_vars",
                subcategory="env_vars.references",
                scope=scope,
                status="verified",
                source_ref=locations[0],
                summary=f"Env var {var} in {scope} ({len(locations)} location(s))",
                join_keys=(f"env:{var}", f"scope:{scope}"),
                raw_fingerprint_input=(
                    f"env_vars.references|{scope}|{var}|"
                    f"{','.join(defaults)}|{','.join(locations)}"
                ),
                data={
                    "var": var,
                    "locations": locations,
                    "defaults": defaults,
                    "source_kinds": source_kinds,
                },
            )
        )
    return signals


def _build_within_scope_conflicts(
    groups: dict[tuple[str, str], list[EnvObservation]],
) -> list[RawSignal]:
    signals: list[RawSignal] = []
    for scope, var in sorted(groups):
        group = groups[(scope, var)]
        effective_defaults = _effective_defaults(group)
        if len(effective_defaults) <= 1:
            continue
        locations = _sorted_locations(group)
        signals.append(
            RawSignal(
                category="env_vars",
                subcategory="env_vars.conflicts",
                scope=scope,
                status="conflict",
                source_ref=locations[0],
                summary=(
                    f"Within-scope default conflict for {var} in {scope}: "
                    f"{effective_defaults}"
                ),
                join_keys=(f"env:{var}", f"scope:{scope}", "conflict:within_scope"),
                raw_fingerprint_input=(
                    f"env_vars.conflicts|within_scope|{scope}|{var}|"
                    f"{','.join(effective_defaults)}"
                ),
                data={
                    "var": var,
                    "kind": "within_scope",
                    "defaults": effective_defaults,
                    "locations": locations,
                },
            )
        )
    return signals


def _build_cross_scope_conflicts(
    groups: dict[tuple[str, str], list[EnvObservation]],
) -> list[RawSignal]:
    core_vars = {var for scope, var in groups if scope == "core"}
    tests_vars = {var for scope, var in groups if scope == "tests"}
    signals: list[RawSignal] = []
    for var in sorted(core_vars & tests_vars):
        core_group = groups[("core", var)]
        tests_group = groups[("tests", var)]
        core_defaults = _effective_defaults(core_group)
        tests_defaults = _effective_defaults(tests_group)
        if not core_defaults or not tests_defaults or core_defaults == tests_defaults:
            continue
        core_locations = _sorted_locations(core_group)
        tests_locations = _sorted_locations(tests_group)
        signals.append(
            RawSignal(
                category="env_vars",
                subcategory="env_vars.conflicts",
                scope="core",
                status="conflict",
                source_ref=core_locations[0],
                summary=(
                    f"Cross-scope core vs tests conflict for {var}: "
                    f"core={core_defaults}, tests={tests_defaults}"
                ),
                join_keys=(
                    f"env:{var}",
                    "scope:core",
                    "scope:tests",
                    "conflict:core_vs_tests",
                ),
                raw_fingerprint_input=(
                    f"env_vars.conflicts|core_vs_tests|{var}|"
                    f"{','.join(core_defaults)}|{','.join(tests_defaults)}"
                ),
                data={
                    "var": var,
                    "kind": "core_vs_tests",
                    "core_defaults": core_defaults,
                    "tests_defaults": tests_defaults,
                    "core_locations": core_locations,
                    "tests_locations": tests_locations,
                },
            )
        )
    return signals


def build_env_signals(observations: tuple[EnvObservation, ...]) -> tuple[RawSignal, ...]:
    _validate_observations(observations)
    unknowns = _build_unknown_signals(observations)
    groups = _group_valid_observations(observations)
    references = _build_reference_signals(groups)
    within_conflicts = _build_within_scope_conflicts(groups)
    cross_conflicts = _build_cross_scope_conflicts(groups)
    return tuple(unknowns + references + within_conflicts + cross_conflicts)
