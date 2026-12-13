"""Deterministic build and CI manifest/workflow parser and drift detector."""

from dataclasses import dataclass
import re
import tomllib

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

_CATEGORY = "build_ci"
_PYTHON_DECLARED_CI_TOOLS: frozenset[str] = frozenset(
    {"pytest", "ruff", "mypy", "flake8"}
)
_PYTHON_CI_TEST_TOOLS: frozenset[str] = frozenset(
    {"pytest", "unittest", "zhiyi verify"}
)

_PKG_SPLIT_RE = re.compile(r"[\[\s<>=!~]")
_PEP503_RE = re.compile(r"[-_.]+")
_TAB_INDENT_RE = re.compile(r"^[ \t]*\t.*\S")
_JOBS_KEY_RE = re.compile(r"^jobs\s*:(?:\s*(?:#.*)?)$")
_RUN_LINE_RE = re.compile(r"^(\s*)(?:-\s+)?(?P<key>run)\s*:\s*(.*)$")
_BLOCK_SCALAR_RE = re.compile(r"^[|>][+-]?\d*(?:\s+#.*)?$")
_TRAILING_COMMENT_RE = re.compile(r"\s+#.*$")


def _compile_tool_pattern(tool: str) -> re.Pattern[str]:
    escaped_parts = r"\s+".join(re.escape(part) for part in tool.split())
    return re.compile(rf"(?<![A-Za-z0-9_-]){escaped_parts}(?![A-Za-z0-9_-])")


_CI_TOOL_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (tool, _compile_tool_pattern(tool)) for tool in KNOWN_CI_TOOLS
)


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


def _has_invalid_segments(rel_path: str) -> bool:
    return any(seg in ("", "..") for seg in rel_path.split("/"))


def _validate_rel_path(rel_path: str) -> None:
    if not isinstance(rel_path, str):
        raise ValueError("rel_path must be a string")
    if not rel_path.strip() or rel_path != rel_path.strip():
        raise ValueError("rel_path must be non-empty without surrounding whitespace")
    if "\\" in rel_path or _has_invalid_segments(rel_path):
        raise ValueError("rel_path must be a normalized relative POSIX path")


def _validate_inputs(rel_path: str, scope: str, content: str) -> None:
    _validate_rel_path(rel_path)
    if not isinstance(scope, str) or scope not in ALLOWED_SCOPES:
        raise ValueError(f"Invalid scope: {scope!r}")
    if not isinstance(content, str):
        raise ValueError("content must be a string")


def _validate_signal_tuple(signals: object, arg_name: str) -> None:
    if not isinstance(signals, tuple):
        raise ValueError(f"{arg_name} must be a tuple of RawSignal")
    if any(not isinstance(item, RawSignal) for item in signals):
        raise ValueError(f"{arg_name} elements must all be RawSignal instances")


def _normalize_pkg_name(dep_spec: str) -> str:
    spec = dep_spec.strip()
    spec = spec.split(";", 1)[0]
    spec = spec.split("@", 1)[0]
    name = _PKG_SPLIT_RE.split(spec.strip(), maxsplit=1)[0]
    if not name:
        return ""
    return _PEP503_RE.sub("-", name).lower()


def _make_invalid_toml_signal(
    rel_path: str, scope: str, exc: tomllib.TOMLDecodeError
) -> RawSignal:
    return RawSignal(
        category=_CATEGORY,
        subcategory="build_ci.unknowns",
        scope=scope,
        status="unknown",
        source_ref=rel_path,
        summary=f"Failed to parse TOML in {rel_path}: {exc}",
        join_keys=(rel_path,),
        raw_fingerprint_input=f"build_ci.unknowns|{scope}|{rel_path}|invalid_toml",
        data={"reason": "invalid_toml", "error": str(exc)},
    )


def _extract_str_list(table: dict[str, object], key: str) -> list[str]:
    raw = table.get(key)
    if not isinstance(raw, list):
        return []
    return [item for item in raw if isinstance(item, str)]


def _extract_pyproject_optional_deps(
    project: dict[str, object],
) -> tuple[list[str], list[str]]:
    raw_opt = project.get("optional-dependencies")
    if not isinstance(raw_opt, dict):
        return ([], [])
    optional_groups = sorted(k for k in raw_opt.keys() if isinstance(k, str))
    optional_dependencies: list[str] = []
    for group in optional_groups:
        optional_dependencies.extend(_extract_str_list(raw_opt, group))
    return (optional_groups, optional_dependencies)


def _extract_group_pkg_names(entries: object) -> list[str]:
    if not isinstance(entries, list):
        return []
    result: list[str] = []
    for item in entries:
        if isinstance(item, str):
            pkg = _normalize_pkg_name(item)
            if pkg:
                result.append(pkg)
    return result


def _extract_dependency_groups(parsed: dict[str, object]) -> list[str]:
    raw_groups = parsed.get("dependency-groups")
    if not isinstance(raw_groups, dict):
        return []
    group_names = sorted(k for k in raw_groups.keys() if isinstance(k, str))
    result: list[str] = []
    for group in group_names:
        result.extend(_extract_group_pkg_names(raw_groups[group]))
    return result


def _extract_pyproject_scripts(project: dict[str, object]) -> dict[str, str]:
    raw_scripts = project.get("scripts")
    if not isinstance(raw_scripts, dict):
        return {}
    return {
        k: v
        for k, v in raw_scripts.items()
        if isinstance(k, str) and isinstance(v, str)
    }


def _extract_cli_module_map(scripts: dict[str, str]) -> dict[str, str]:
    cli_module_map: dict[str, str] = {}
    for cmd, target in scripts.items():
        if not cmd.strip() or not target.strip():
            continue
        mod = target.split(":", 1)[0].strip()
        if mod:
            cli_module_map[cmd] = mod
    return cli_module_map


def parse_pyproject_toml(
    rel_path: str, scope: str, content: str
) -> tuple[RawSignal, ...]:
    _validate_inputs(rel_path, scope, content)
    try:
        parsed = tomllib.loads(content)
    except tomllib.TOMLDecodeError as exc:
        return (_make_invalid_toml_signal(rel_path, scope, exc),)

    raw_project = parsed.get("project")
    project: dict[str, object] = raw_project if isinstance(raw_project, dict) else {}
    raw_name = project.get("name")
    name = raw_name if isinstance(raw_name, str) else ""
    deps = _extract_str_list(project, "dependencies")
    optional_groups, opt_deps = _extract_pyproject_optional_deps(project)
    all_opt_deps = opt_deps + _extract_dependency_groups(parsed)
    scripts = _extract_pyproject_scripts(project)
    cli_module_map = _extract_cli_module_map(scripts)
    join_keys = (rel_path, f"python:{name}") if name else (rel_path,)
    signal = RawSignal(
        category=_CATEGORY,
        subcategory="build_ci.dependencies",
        scope=scope,
        status="verified",
        source_ref=rel_path,
        summary=f"Parsed Python manifest {rel_path} ({len(deps)} dependencies)",
        join_keys=join_keys,
        raw_fingerprint_input=f"build_ci.dependencies|{scope}|{rel_path}|python|{name}",
        data={
            "ecosystem": "python",
            "name": name,
            "dependencies": deps,
            "optional_groups": optional_groups,
            "optional_dependencies": all_opt_deps,
            "scripts": scripts,
            "cli_module_map": cli_module_map,
        },
    )
    return (signal,)


def _sorted_table_keys(parsed: dict[str, object], key: str) -> list[str]:
    table = parsed.get(key)
    if not isinstance(table, dict):
        return []
    return sorted(k for k in table.keys() if isinstance(k, str))


def _extract_cargo_bins(parsed: dict[str, object]) -> list[str]:
    raw_bins = parsed.get("bin")
    if not isinstance(raw_bins, list):
        return []
    bins: list[str] = []
    for entry in raw_bins:
        if isinstance(entry, dict):
            bin_name = entry.get("name")
            if isinstance(bin_name, str) and bin_name.strip():
                bins.append(bin_name)
    return sorted(bins)


def parse_cargo_toml(
    rel_path: str, scope: str, content: str
) -> tuple[RawSignal, ...]:
    _validate_inputs(rel_path, scope, content)
    try:
        parsed = tomllib.loads(content)
    except tomllib.TOMLDecodeError as exc:
        return (_make_invalid_toml_signal(rel_path, scope, exc),)

    raw_package = parsed.get("package")
    package: dict[str, object] = raw_package if isinstance(raw_package, dict) else {}
    raw_name = package.get("name")
    name = raw_name if isinstance(raw_name, str) else ""
    deps = _sorted_table_keys(parsed, "dependencies")
    dev_deps = _sorted_table_keys(parsed, "dev-dependencies")
    bins = _extract_cargo_bins(parsed)
    join_keys = (rel_path, f"rust:{name}") if name else (rel_path,)
    signal = RawSignal(
        category=_CATEGORY,
        subcategory="build_ci.dependencies",
        scope=scope,
        status="verified",
        source_ref=rel_path,
        summary=f"Parsed Cargo manifest {rel_path} ({len(deps)} dependencies)",
        join_keys=join_keys,
        raw_fingerprint_input=f"build_ci.dependencies|{scope}|{rel_path}|rust|{name}",
        data={
            "ecosystem": "rust",
            "name": name,
            "dependencies": deps,
            "dev_dependencies": dev_deps,
            "bins": bins,
        },
    )
    return (signal,)


def _validate_workflow_text(content: str) -> str | None:
    if not content.strip():
        return "empty_workflow"
    lines = content.splitlines()
    if any(_TAB_INDENT_RE.match(line) for line in lines):
        return "tab_indentation"
    if not any(_JOBS_KEY_RE.match(line) for line in lines):
        return "missing_jobs"
    return None


def _clean_single_line_run(raw_val: str) -> str:
    if len(raw_val) >= 2 and raw_val[0] == raw_val[-1] and raw_val[0] in ("'", '"'):
        return raw_val[1:-1].strip()
    return _TRAILING_COMMENT_RE.sub("", raw_val).strip()


def _consume_block_scalar(
    lines: list[str], start_idx: int, run_col: int
) -> tuple[list[str], int]:
    commands: list[str] = []
    j = start_idx
    while j < len(lines):
        line = lines[j]
        if not line.strip():
            j += 1
            continue
        indent = len(line) - len(line.lstrip(" "))
        if indent <= run_col:
            break
        cmd = line.strip()
        if not cmd.startswith("#"):
            commands.append(cmd)
        j += 1
    return (commands, j)


def _extract_run_steps(lines: list[str]) -> list[str]:
    run_steps: list[str] = []
    i = 0
    while i < len(lines):
        match = _RUN_LINE_RE.match(lines[i])
        if not match:
            i += 1
            continue
        run_col = match.start("key")
        raw_val = match.group(3).strip()
        if _BLOCK_SCALAR_RE.match(raw_val):
            block_cmds, i = _consume_block_scalar(lines, i + 1, run_col)
            run_steps.extend(block_cmds)
        else:
            cmd = _clean_single_line_run(raw_val)
            if cmd and not cmd.startswith("#"):
                run_steps.append(cmd)
            i += 1
    return run_steps


def _detect_ci_tools(run_steps: list[str]) -> list[str]:
    found = [
        tool
        for tool, pattern in _CI_TOOL_PATTERNS
        if any(pattern.search(step) for step in run_steps)
    ]
    return sorted(found)


def parse_github_workflow(
    rel_path: str, scope: str, content: str
) -> tuple[RawSignal, ...]:
    _validate_inputs(rel_path, scope, content)
    detail = _validate_workflow_text(content)
    if detail is not None:
        unknown_signal = RawSignal(
            category=_CATEGORY,
            subcategory="build_ci.unknowns",
            scope=scope,
            status="unknown",
            source_ref=rel_path,
            summary=f"Invalid GitHub workflow in {rel_path}: {detail}",
            join_keys=(rel_path,),
            raw_fingerprint_input=f"build_ci.unknowns|{scope}|{rel_path}|invalid_workflow|{detail}",
            data={"reason": "invalid_workflow", "detail": detail},
        )
        return (unknown_signal,)

    run_steps = _extract_run_steps(content.splitlines())
    tools = _detect_ci_tools(run_steps)
    signal = RawSignal(
        category=_CATEGORY,
        subcategory="build_ci.workflows",
        scope=scope,
        status="verified",
        source_ref=rel_path,
        summary=f"Parsed GitHub workflow {rel_path} ({len(run_steps)} run steps, {len(tools)} tools)",
        join_keys=(rel_path,),
        raw_fingerprint_input=f"build_ci.workflows|{scope}|{rel_path}|{','.join(tools)}",
        data={"run_steps": run_steps, "tools": tools},
    )
    return (signal,)


def _is_core_python_manifest(sig: RawSignal) -> bool:
    return (
        sig.scope == "core"
        and sig.subcategory == "build_ci.dependencies"
        and sig.status == "verified"
        and sig.data.get("ecosystem") == "python"
    )


def _is_core_workflow(sig: RawSignal) -> bool:
    return (
        sig.scope == "core"
        and sig.subcategory == "build_ci.workflows"
        and sig.status == "verified"
    )


def _extract_manifest_packages(sig: RawSignal) -> set[str]:
    packages: set[str] = set()
    for field in ("dependencies", "optional_dependencies"):
        raw = sig.data.get(field)
        if not isinstance(raw, list):
            continue
        for item in raw:
            if isinstance(item, str):
                pkg = _normalize_pkg_name(item)
                if pkg:
                    packages.add(pkg)
    return packages


def _collect_core_python_packages(
    dep_signals: tuple[RawSignal, ...],
) -> tuple[list[RawSignal], set[str]]:
    manifests = sorted(
        (sig for sig in dep_signals if _is_core_python_manifest(sig)),
        key=lambda sig: sig.source_ref,
    )
    declared_packages: set[str] = set()
    for manifest in manifests:
        declared_packages.update(_extract_manifest_packages(manifest))
    return (manifests, declared_packages)


def _collect_core_workflow_tools(
    workflow_signals: tuple[RawSignal, ...],
) -> dict[str, set[str]]:
    tool_to_workflows: dict[str, set[str]] = {}
    for sig in workflow_signals:
        if not _is_core_workflow(sig):
            continue
        raw_tools = sig.data.get("tools")
        if not isinstance(raw_tools, list):
            continue
        for tool in raw_tools:
            if isinstance(tool, str):
                tool_to_workflows.setdefault(tool, set()).add(sig.source_ref)
    return tool_to_workflows


def detect_manifest_ci_drift(
    dep_signals: tuple[RawSignal, ...],
    workflow_signals: tuple[RawSignal, ...],
) -> tuple[RawSignal, ...]:
    _validate_signal_tuple(dep_signals, "dep_signals")
    _validate_signal_tuple(workflow_signals, "workflow_signals")
    core_python_manifests, declared_packages = _collect_core_python_packages(
        dep_signals
    )
    tool_to_workflows = _collect_core_workflow_tools(workflow_signals)
    drift_signals: list[RawSignal] = []

    for tool in sorted(_PYTHON_DECLARED_CI_TOOLS):
        if tool in tool_to_workflows and tool not in declared_packages:
            workflows = sorted(tool_to_workflows[tool])
            drift_signals.append(
                RawSignal(
                    category=_CATEGORY,
                    subcategory="build_ci.drift",
                    scope="core",
                    status="gap",
                    source_ref=workflows[0],
                    summary=f"CI tool '{tool}' is used in workflow(s) but not declared in core Python manifests",
                    join_keys=(workflows[0], f"tool:{tool}"),
                    raw_fingerprint_input=f"build_ci.drift|core|undeclared_ci_tool|{tool}|{','.join(workflows)}",
                    data={
                        "kind": "undeclared_ci_tool",
                        "tool": tool,
                        "workflows": workflows,
                    },
                )
            )

    if core_python_manifests and set(tool_to_workflows.keys()).isdisjoint(
        _PYTHON_CI_TEST_TOOLS
    ):
        for manifest in core_python_manifests:
            drift_signals.append(
                RawSignal(
                    category=_CATEGORY,
                    subcategory="build_ci.drift",
                    scope="core",
                    status="gap",
                    source_ref=manifest.source_ref,
                    summary=f"Core Python manifest {manifest.source_ref} has no CI test step",
                    join_keys=(manifest.source_ref, "no_ci_test_step"),
                    raw_fingerprint_input=f"build_ci.drift|core|no_ci_test_step|{manifest.source_ref}",
                    data={
                        "kind": "no_ci_test_step",
                        "manifest": manifest.source_ref,
                    },
                )
            )

    return tuple(drift_signals)
