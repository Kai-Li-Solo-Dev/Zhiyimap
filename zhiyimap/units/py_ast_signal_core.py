"""Pure Python AST signal extraction core (v2.1)."""

import ast
from dataclasses import dataclass
import re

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


def _validate_rel_path(rel_path: object) -> str:
    if not isinstance(rel_path, str) or rel_path == "":
        raise ValueError("rel_path must be a non-empty string")
    if rel_path.startswith("/") or rel_path.endswith("/"):
        raise ValueError("rel_path must not start or end with '/'")
    if "\\" in rel_path or ".." in rel_path.split("/"):
        raise ValueError("rel_path must not contain backslashes or '..' segments")
    return rel_path


def _validate_include_import_details(include_import_details: object) -> None:
    if not isinstance(include_import_details, bool):
        raise ValueError("include_import_details must be a bool")


def _validate_source_inputs(
    rel_path: object,
    scope: object,
    content: object,
    complexity_threshold: object,
    include_import_details: object = False,
) -> None:
    _validate_rel_path(rel_path)
    if not isinstance(scope, str) or scope not in ALLOWED_SCOPES or scope == "tests":
        raise ValueError("scope must be an allowed non-test scope")
    if not isinstance(content, str):
        raise ValueError("content must be a string")
    if (
        isinstance(complexity_threshold, bool)
        or not isinstance(complexity_threshold, int)
        or complexity_threshold < 1
    ):
        raise ValueError("complexity_threshold must be an integer >= 1")
    _validate_include_import_details(include_import_details)


def _validate_relative_import_inputs(
    rel_path: object,
    level: object,
    module: object,
) -> None:
    _validate_rel_path(rel_path)
    if isinstance(level, bool) or not isinstance(level, int) or level < 0:
        raise ValueError("level must be a non-negative integer")
    if module is not None and not isinstance(module, str):
        raise ValueError("module must be a string or None")


def _validate_test_ref_inputs(
    rel_path: object,
    content: object,
    cli_entrypoints: object,
) -> None:
    _validate_rel_path(rel_path)
    if not isinstance(content, str):
        raise ValueError("content must be a string")
    if not isinstance(cli_entrypoints, tuple):
        raise ValueError("cli_entrypoints must be a tuple of non-empty strings")
    for entry in cli_entrypoints:
        if not isinstance(entry, str) or entry == "":
            raise ValueError("each cli_entrypoint must be a non-empty string")


def _validate_path_tuple(paths: object, name: str) -> None:
    if not isinstance(paths, tuple):
        raise ValueError(f"{name} must be a tuple of relative paths")
    for item in paths:
        _validate_rel_path(item)


def _validate_ref_set(all_test_refs: object) -> None:
    if not isinstance(all_test_refs, (set, frozenset)):
        raise ValueError("all_test_refs must be a set or frozenset of strings")
    for ref in all_test_refs:
        if not isinstance(ref, str) or ref == "":
            raise ValueError("each test ref must be a non-empty string")


def _validate_cli_map(cli_module_map: object) -> None:
    if cli_module_map is None:
        return
    if not isinstance(cli_module_map, dict):
        raise ValueError("cli_module_map must be a dict or None")
    for key, val in cli_module_map.items():
        if (
            not isinstance(key, str)
            or key == ""
            or not isinstance(val, str)
            or val == ""
        ):
            raise ValueError("cli_module_map keys and values must be non-empty strings")


def _validate_core_imported_modules(core_imported_modules: object) -> None:
    if not isinstance(core_imported_modules, frozenset):
        raise ValueError("core_imported_modules must be a frozenset of strings")
    for item in core_imported_modules:
        if not isinstance(item, str) or item == "":
            raise ValueError("each core imported module must be a non-empty string")


def compute_cyclomatic_approx(node: ast.AST) -> int:
    if not isinstance(node, ast.AST):
        raise ValueError("node must be an ast.AST")
    cc = 1
    for child in ast.walk(node):
        if isinstance(child, BRANCH_NODES):
            cc += 1
        elif isinstance(child, ast.BoolOp):
            cc += max(0, len(child.values) - 1)
    return cc


def resolve_relative_import(rel_path: str, level: int, module: str | None) -> str:
    _validate_relative_import_inputs(rel_path, level, module)
    mod = module or ""
    if level == 0:
        return mod
    pkg_segments = rel_path.split("/")[:-1]
    up = level - 1
    if up > len(pkg_segments):
        return "." * level + mod
    base = pkg_segments[: len(pkg_segments) - up]
    extra = mod.split(".") if mod else []
    joined = ".".join(base + extra)
    return joined or ("." * level)


def _make_unparseable_non_python_signal(rel_path: str, scope: str) -> RawSignal:
    filename = rel_path.rsplit("/", 1)[-1]
    ext = "." + filename.rsplit(".", 1)[-1] if "." in filename else ""
    ext_label = ext or "<none>"
    return RawSignal(
        category="hotspots",
        subcategory="hotspots.unparseable",
        scope=scope,
        status="unknown",
        source_ref=rel_path,
        summary=f"Unsupported non-Python source file: {rel_path} (ext={ext_label})",
        join_keys=(rel_path,),
        raw_fingerprint_input=f"hotspots.unparseable|{scope}|{rel_path}|unsupported_language|{ext}",
        data={"reason": "unsupported_language", "ext": ext},
    )


def _make_syntax_error_signal(rel_path: str, scope: str, exc: SyntaxError) -> RawSignal:
    lineno = exc.lineno if isinstance(exc.lineno, int) and exc.lineno > 0 else 1
    msg = exc.msg
    return RawSignal(
        category="hotspots",
        subcategory="hotspots.unparseable",
        scope=scope,
        status="unknown",
        source_ref=f"{rel_path}:{lineno}",
        summary=f"Python syntax error in {rel_path}:{lineno}: {msg}",
        join_keys=(rel_path,),
        raw_fingerprint_input=f"hotspots.unparseable|{scope}|{rel_path}:{lineno}|syntax_error|{msg}",
        data={"reason": "syntax_error", "msg": msg, "line": lineno},
    )


def _format_func_signature(node: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    params = [a.arg for a in node.args.posonlyargs]
    params.extend(a.arg for a in node.args.args)
    if node.args.vararg is not None:
        params.append(f"*{node.args.vararg.arg}")
    params.extend(a.arg for a in node.args.kwonlyargs)
    if node.args.kwarg is not None:
        params.append(f"**{node.args.kwarg.arg}")
    return f"def {node.name}({', '.join(params)})"


def _make_complexity_signal(
    rel_path: str,
    scope: str,
    symbol: str,
    cc: int,
    threshold: int,
    lineno: int,
) -> RawSignal:
    return RawSignal(
        category="hotspots",
        subcategory="hotspots.complexity",
        scope=scope,
        status="gap",
        source_ref=f"{rel_path}:{lineno}",
        summary=f"High cyclomatic complexity in {symbol} (cc={cc} >= {threshold})",
        join_keys=(rel_path, symbol),
        raw_fingerprint_input=f"hotspots.complexity|{scope}|{rel_path}:{lineno}|{symbol}|{cc}",
        data={"symbol": symbol, "cc": cc, "threshold": threshold, "line": lineno},
    )


def _inspect_func_node(
    node: ast.FunctionDef | ast.AsyncFunctionDef,
    rel_path: str,
    scope: str,
    threshold: int,
) -> tuple[list[str], int, list[RawSignal]]:
    cc = compute_cyclomatic_approx(node)
    pubs = [_format_func_signature(node)] if not node.name.startswith("_") else []
    hotspots = (
        [_make_complexity_signal(rel_path, scope, node.name, cc, threshold, node.lineno)]
        if cc >= threshold
        else []
    )
    return (pubs, cc, hotspots)


def _inspect_class_node(
    cls_node: ast.ClassDef,
    rel_path: str,
    scope: str,
    threshold: int,
) -> tuple[list[str], int, int, list[RawSignal]]:
    pubs = [f"class {cls_node.name}"] if not cls_node.name.startswith("_") else []
    method_count = 0
    local_max_cc = 0
    hotspots: list[RawSignal] = []
    for member in cls_node.body:
        if isinstance(member, (ast.FunctionDef, ast.AsyncFunctionDef)):
            method_count += 1
            cc = compute_cyclomatic_approx(member)
            local_max_cc = max(local_max_cc, cc)
            if cc >= threshold:
                hotspots.append(
                    _make_complexity_signal(
                        rel_path,
                        scope,
                        f"{cls_node.name}.{member.name}",
                        cc,
                        threshold,
                        member.lineno,
                    )
                )
    return (pubs, method_count, local_max_cc, hotspots)


def _collect_source_import_from(
    node: ast.ImportFrom,
    rel_path: str,
    imports: set[str],
) -> None:
    if node.level == 0:
        imports.add(node.module or "")
        return
    if node.module is not None:
        imports.add(resolve_relative_import(rel_path, node.level, node.module))
        return
    for alias in node.names:
        if alias.name != "*":
            imports.add(resolve_relative_import(rel_path, node.level, alias.name))


def _collect_source_import(
    node: ast.Import | ast.ImportFrom,
    rel_path: str,
    imports: set[str],
) -> None:
    if isinstance(node, ast.Import):
        for alias in node.names:
            imports.add(alias.name)
    else:
        _collect_source_import_from(node, rel_path, imports)


def _collect_all_source_imports(tree: ast.Module, rel_path: str) -> set[str]:
    imports: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            _collect_source_import(node, rel_path, imports)
    return imports


def _collect_from_import_details(
    node: ast.ImportFrom,
    rel_path: str,
    from_imports: dict[str, set[str]],
) -> None:
    base = (
        (node.module or "")
        if node.level == 0
        else resolve_relative_import(rel_path, node.level, node.module)
    )
    if not base or base.startswith("."):
        return
    names = from_imports.setdefault(base, set())
    for alias in node.names:
        names.add(alias.name)


def _collect_all_source_import_details(
    tree: ast.Module,
    rel_path: str,
) -> tuple[list[str], dict[str, list[str]]]:
    direct_imports: set[str] = set()
    from_imports: dict[str, set[str]] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                direct_imports.add(alias.name)
        elif isinstance(node, ast.ImportFrom):
            _collect_from_import_details(node, rel_path, from_imports)
    return (
        sorted(direct_imports),
        {k: sorted(from_imports[k]) for k in sorted(from_imports)},
    )


def _make_imports_signal(
    rel_path: str,
    scope: str,
    imports: set[str],
    tree: ast.Module,
    include_import_details: bool,
) -> RawSignal:
    sorted_imports = sorted(imports)
    data: dict[str, object] = {"imports": sorted_imports}
    if include_import_details:
        direct_imports, from_imports = _collect_all_source_import_details(
            tree, rel_path
        )
        data["direct_imports"] = direct_imports
        data["from_imports"] = from_imports
    return RawSignal(
        category="interfaces",
        subcategory="interfaces.imports",
        scope=scope,
        status="verified",
        source_ref=rel_path,
        summary=f"Imports for {rel_path}: {len(sorted_imports)} modules",
        join_keys=(rel_path,),
        raw_fingerprint_input=(
            f"interfaces.imports|{scope}|{rel_path}|" + ",".join(sorted_imports)
        ),
        data=data,
    )


def _inspect_top_level_body(
    tree: ast.Module,
    rel_path: str,
    scope: str,
    threshold: int,
) -> tuple[list[str], int, int, list[RawSignal]]:
    pub_symbols: list[str] = []
    func_count = 0
    max_cc = 0
    hotspots: list[RawSignal] = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            pubs, cc, fn_hotspots = _inspect_func_node(node, rel_path, scope, threshold)
            func_count += 1
            max_cc = max(max_cc, cc)
            pub_symbols.extend(pubs)
            hotspots.extend(fn_hotspots)
        elif isinstance(node, ast.ClassDef):
            pubs, method_count, cls_max_cc, cls_hotspots = _inspect_class_node(
                node, rel_path, scope, threshold
            )
            func_count += method_count
            max_cc = max(max_cc, cls_max_cc)
            pub_symbols.extend(pubs)
            hotspots.extend(cls_hotspots)
    return (pub_symbols, func_count, max_cc, hotspots)


def extract_source_signals(
    rel_path: str,
    scope: str,
    content: str,
    complexity_threshold: int = DEFAULT_COMPLEXITY_THRESHOLD,
    *,
    include_import_details: bool = False,
) -> tuple[RawSignal, ...]:
    _validate_source_inputs(
        rel_path, scope, content, complexity_threshold, include_import_details
    )
    if not rel_path.endswith(".py"):
        return (_make_unparseable_non_python_signal(rel_path, scope),)
    try:
        tree = ast.parse(content, filename=rel_path)
    except SyntaxError as exc:
        return (_make_syntax_error_signal(rel_path, scope, exc),)

    pub_symbols, func_count, max_cc, hotspots = _inspect_top_level_body(
        tree, rel_path, scope, complexity_threshold
    )
    imports = _collect_all_source_imports(tree, rel_path)
    loc = len(content.splitlines())

    signals: list[RawSignal] = [
        RawSignal(
            category="interfaces",
            subcategory="interfaces.modules",
            scope=scope,
            status="verified",
            source_ref=rel_path,
            summary=(
                f"Module {rel_path}: {loc} LOC, {len(pub_symbols)} public symbols, "
                f"{func_count} functions, max CC {max_cc}"
            ),
            join_keys=(rel_path,),
            raw_fingerprint_input=(
                f"interfaces.modules|{scope}|{rel_path}|{loc}|"
                f"{len(pub_symbols)}|{func_count}|{max_cc}"
            ),
            data={
                "loc": loc,
                "public_count": len(pub_symbols),
                "func_count": func_count,
                "max_cc": max_cc,
            },
        )
    ]

    if pub_symbols:
        signals.append(
            RawSignal(
                category="interfaces",
                subcategory="interfaces.public_api",
                scope=scope,
                status="verified",
                source_ref=rel_path,
                summary=f"Public API for {rel_path}: {len(pub_symbols)} symbols",
                join_keys=(rel_path,),
                raw_fingerprint_input=(
                    f"interfaces.public_api|{scope}|{rel_path}|"
                    + ",".join(pub_symbols)
                ),
                data={"symbols": list(pub_symbols)},
            )
        )

    if imports:
        signals.append(
            _make_imports_signal(
                rel_path, scope, imports, tree, include_import_details
            )
        )

    signals.extend(hotspots)
    return tuple(signals)


def _collect_import_refs(node: ast.Import, refs: set[str]) -> None:
    for alias in node.names:
        refs.add(alias.name)
        refs.add(alias.name.split(".")[-1])


def _collect_import_from_refs(node: ast.ImportFrom, refs: set[str]) -> None:
    if node.module:
        refs.add(node.module)
        refs.add(node.module.split(".")[-1])
    for alias in node.names:
        refs.add(alias.name)


def _collect_string_ref(val: str, cli_set: frozenset[str], refs: set[str]) -> None:
    if len(val) <= _MAX_DOTTED_REF_LEN and _DOTTED_IDENT_RE.fullmatch(val):
        refs.add(val)
    if val in cli_set:
        refs.add(val)


def _collect_node_refs(
    node: ast.AST,
    cli_set: frozenset[str],
    refs: set[str],
) -> None:
    if isinstance(node, ast.Import):
        _collect_import_refs(node, refs)
    elif isinstance(node, ast.ImportFrom):
        _collect_import_from_refs(node, refs)
    elif isinstance(node, ast.Constant) and isinstance(node.value, str):
        _collect_string_ref(node.value, cli_set, refs)


def extract_test_references(
    rel_path: str,
    content: str,
    cli_entrypoints: tuple[str, ...] = (),
) -> tuple[str, ...]:
    _validate_test_ref_inputs(rel_path, content, cli_entrypoints)
    try:
        tree = ast.parse(content, filename=rel_path)
    except SyntaxError:
        return ()
    cli_set = frozenset(cli_entrypoints)
    refs: set[str] = set()
    for node in ast.walk(tree):
        _collect_node_refs(node, cli_set, refs)
    return tuple(sorted(refs))


def _matches_cli_map(
    dotted: str,
    effective_refs: frozenset[str],
    cli_items: tuple[tuple[str, str], ...],
) -> bool:
    for entrypoint, target_dotted in cli_items:
        if entrypoint in effective_refs and (
            dotted == target_dotted
            or target_dotted.startswith(dotted + ".")
            or dotted.startswith(target_dotted + ".")
        ):
            return True
    return False


def _is_module_referenced(
    dotted: str,
    stem: str,
    lower_test_paths: tuple[str, ...],
    effective_refs: frozenset[str],
    cli_items: tuple[tuple[str, str], ...],
) -> bool:
    if dotted in effective_refs or stem in effective_refs:
        return True
    prefix = dotted + "."
    suffix = "." + stem
    if any(ref.startswith(prefix) or ref.endswith(suffix) for ref in effective_refs):
        return True
    lower_stem = stem.lower()
    if any(lower_stem in p for p in lower_test_paths):
        return True
    return _matches_cli_map(dotted, effective_refs, cli_items)


def find_unreferenced_core_modules(
    core_module_paths: tuple[str, ...],
    test_file_paths: tuple[str, ...],
    all_test_refs: frozenset[str] | set[str],
    cli_module_map: dict[str, str] | None = None,
    core_imported_modules: frozenset[str] = frozenset(),
) -> tuple[RawSignal, ...]:
    _validate_path_tuple(core_module_paths, "core_module_paths")
    _validate_path_tuple(test_file_paths, "test_file_paths")
    _validate_ref_set(all_test_refs)
    _validate_cli_map(cli_module_map)
    _validate_core_imported_modules(core_imported_modules)

    effective_refs: frozenset[str] = frozenset(all_test_refs) | core_imported_modules
    lower_test_paths = tuple(p.lower() for p in test_file_paths)
    cli_items = tuple(cli_module_map.items()) if cli_module_map else ()

    signals: list[RawSignal] = []
    for mod in core_module_paths:
        if not mod.endswith(".py") or mod.rsplit("/", 1)[-1] in _EXEMPT_BASENAMES:
            continue
        dotted = mod[:-3].replace("/", ".")
        stem = dotted.rsplit(".", 1)[-1]
        if not _is_module_referenced(
            dotted, stem, lower_test_paths, effective_refs, cli_items
        ):
            signals.append(
                RawSignal(
                    category="verification",
                    subcategory="verification.unreferenced_modules",
                    scope="core",
                    status="gap",
                    source_ref=mod,
                    summary=f"Unreferenced core module: {mod} ({dotted})",
                    join_keys=(mod, dotted),
                    raw_fingerprint_input=(
                        f"verification.unreferenced_modules|core|{mod}|{dotted}"
                    ),
                    data={"module": mod, "dotted": dotted},
                )
            )
    return tuple(signals)
