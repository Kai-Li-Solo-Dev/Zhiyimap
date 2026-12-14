"""Grading test suite for py_ast_signal_core (v2.0)."""

from __future__ import annotations

import ast
from dataclasses import FrozenInstanceError

import pytest

from py_ast_signal_core import (
    ALLOWED_SCOPES,
    DEFAULT_COMPLEXITY_THRESHOLD,
    RawSignal,
    compute_cyclomatic_approx,
    extract_source_signals,
    extract_test_references,
    find_unreferenced_core_modules,
    resolve_relative_import,
)


# ---------------------------------------------------------------------------
# Constants & RawSignal contract
# ---------------------------------------------------------------------------


def test_constants_values() -> None:
    assert ALLOWED_SCOPES == frozenset({"core", "tests", "examples", "docs"})
    assert "ignored" not in ALLOWED_SCOPES
    assert DEFAULT_COMPLEXITY_THRESHOLD == 10


def test_raw_signal_is_frozen_and_has_nine_fields() -> None:
    sig = RawSignal(
        category="interfaces",
        subcategory="interfaces.modules",
        scope="core",
        status="verified",
        source_ref="pkg/mod.py",
        summary="Module summary",
        join_keys=("pkg/mod.py",),
        raw_fingerprint_input="fp",
        data={"loc": 1},
    )
    assert sig.category == "interfaces"
    assert sig.data == {"loc": 1}
    with pytest.raises(FrozenInstanceError):
        sig.status = "gap"  # type: ignore[misc]


# ---------------------------------------------------------------------------
# compute_cyclomatic_approx
# ---------------------------------------------------------------------------


def test_compute_cyclomatic_approx_simple_function() -> None:
    tree = ast.parse("def f(x):\n    return x + 1\n")
    assert compute_cyclomatic_approx(tree.body[0]) == 1


def test_compute_cyclomatic_approx_all_branch_nodes_and_boolop() -> None:
    code = """
async def complex_fn(items, ctx, val):
    if items and ctx and val:
        for x in items:
            pass
    async for y in items:
        pass
    while False:
        pass
    try:
        with ctx:
            pass
        async with ctx:
            pass
    except ValueError:
        pass
    z = 1 if val else 2
    match val:
        case 1:
            return z
        case _:
            return 0
"""
    tree = ast.parse(code)
    fn_node = tree.body[0]
    # Base 1 + If(1) + BoolOp(3 values -> +2) + For(1) + AsyncFor(1) + While(1)
    # + Try(1) + With(1) + AsyncWith(1) + ExceptHandler(1) + IfExp(1) + Match(1) = 13
    assert compute_cyclomatic_approx(fn_node) == 13


@pytest.mark.parametrize("bad_node", [None, "def f(): pass", 42, object()])
def test_compute_cyclomatic_approx_rejects_non_ast(bad_node: object) -> None:
    with pytest.raises(ValueError):
        compute_cyclomatic_approx(bad_node)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# resolve_relative_import (v1.1)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("rel_path", "module", "expected"),
    [
        ("aider/coders/editblock_coder.py", "os.path", "os.path"),
        ("foo.py", "collections", "collections"),
        ("foo.py", None, ""),
        ("foo.py", "", ""),
    ],
)
def test_resolve_relative_import_level_zero(
    rel_path: str, module: str | None, expected: str
) -> None:
    assert resolve_relative_import(rel_path, 0, module) == expected


@pytest.mark.parametrize(
    ("rel_path", "level", "module", "expected"),
    [
        ("aider/coders/editblock_coder.py", 1, "base_coder", "aider.coders.base_coder"),
        ("aider/coders/editblock_coder.py", 1, "sub.mod", "aider.coders.sub.mod"),
        ("aider/coders/editblock_coder.py", 2, "utils", "aider.utils"),
        ("aider/coders/editblock_coder.py", 2, "utils.io", "aider.utils.io"),
        ("aider/coders/editblock_coder.py", 3, "top_mod", "top_mod"),
        ("aider/coders/__init__.py", 1, "base_coder", "aider.coders.base_coder"),
        ("foo.py", 1, "bar", "bar"),
    ],
)
def test_resolve_relative_import_nested_and_root_paths(
    rel_path: str, level: int, module: str | None, expected: str
) -> None:
    assert resolve_relative_import(rel_path, level, module) == expected


@pytest.mark.parametrize(
    ("rel_path", "level", "module", "expected"),
    [
        ("aider/coders/editblock_coder.py", 1, None, "aider.coders"),
        ("aider/coders/editblock_coder.py", 2, "", "aider"),
        ("aider/coders/editblock_coder.py", 3, None, "..."),
        ("aider/coders/editblock_coder.py", 3, "", "..."),
        ("foo.py", 1, None, "."),
        ("foo.py", 1, "", "."),
        ("aider/coders/editblock_coder.py", 4, "outside", "....outside"),
        ("aider/coders/editblock_coder.py", 4, None, "...."),
        ("foo.py", 2, "parent", "..parent"),
        ("foo.py", 2, None, ".."),
    ],
)
def test_resolve_relative_import_empty_result_and_escape_fallbacks(
    rel_path: str, level: int, module: str | None, expected: str
) -> None:
    assert resolve_relative_import(rel_path, level, module) == expected


@pytest.mark.parametrize(
    ("rel_path", "level", "module"),
    [
        ("", 1, "mod"),
        ("/abs/path.py", 1, "mod"),
        ("trailing/", 1, "mod"),
        ("win\\path.py", 1, "mod"),
        ("a/../b.py", 1, "mod"),
        (None, 1, "mod"),
        ("a/b.py", -1, "mod"),
        ("a/b.py", True, "mod"),
        ("a/b.py", False, "mod"),
        ("a/b.py", "1", "mod"),
        ("a/b.py", 1.5, "mod"),
        ("a/b.py", None, "mod"),
        ("a/b.py", 1, 123),
        ("a/b.py", 1, ["mod"]),
        ("a/b.py", 1, b"mod"),
    ],
)
def test_resolve_relative_import_fail_closed_value_error(
    rel_path: object, level: object, module: object
) -> None:
    with pytest.raises(ValueError):
        resolve_relative_import(rel_path, level, module)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# extract_source_signals: valid Python AST
# ---------------------------------------------------------------------------


def test_extract_source_signals_full_module_and_exact_ordering() -> None:
    code = """\
import os
import pkg.sub as s
from . import rel_a
from ..parent import rel_b
from collections import Counter

def _private_heavy(x):
    if x == 1:
        return 1
    if x == 2:
        return 2
    return 0

def public_fn(a, b, *args, kw=1, **kwargs):
    return a + b

async def async_pub(x):
    if x and True:
        return x
    return 0

class _Hidden:
    def method_a(self):
        return 1

class PublicClass:
    def simple(self):
        return 1

    async def heavy_method(self, n):
        if n == 1:
            return 1
        if n == 2:
            return 2
        return 0
"""
    signals = extract_source_signals("zhiyi/core.py", "core", code, complexity_threshold=3)
    subcategories = [s.subcategory for s in signals]
    assert subcategories == [
        "interfaces.modules",
        "interfaces.public_api",
        "interfaces.imports",
        "hotspots.complexity",
        "hotspots.complexity",
        "hotspots.complexity",
    ]

    mod_sig = signals[0]
    assert mod_sig.category == "interfaces"
    assert mod_sig.scope == "core"
    assert mod_sig.status == "verified"
    assert mod_sig.source_ref == "zhiyi/core.py"
    assert mod_sig.data == {
        "loc": len(code.splitlines()),
        "public_count": 3,
        "func_count": 6,
        "max_cc": 3,
    }

    pub_sig = signals[1]
    assert pub_sig.category == "interfaces"
    assert pub_sig.status == "verified"
    assert pub_sig.data == {
        "symbols": [
            "def public_fn(a, b, *args, kw, **kwargs)",
            "def async_pub(x)",
            "class PublicClass",
        ]
    }

    imp_sig = signals[2]
    assert imp_sig.category == "interfaces"
    assert imp_sig.status == "verified"
    assert imp_sig.data == {
        "imports": ["collections", "os", "parent", "pkg.sub", "zhiyi.rel_a"]
    }

    hotspots = signals[3:]
    assert [h.data["symbol"] for h in hotspots] == [
        "_private_heavy",
        "async_pub",
        "PublicClass.heavy_method",
    ]
    lines = [h.data["line"] for h in hotspots]
    assert lines == sorted(lines)
    for h in hotspots:
        assert h.category == "hotspots"
        assert h.status == "gap"
        assert h.scope == "core"
        assert h.source_ref == f"zhiyi/core.py:{h.data['line']}"
        assert h.data["cc"] == 3
        assert h.data["threshold"] == 3


def test_extract_source_signals_relative_imports_with_and_without_module() -> None:
    code = """\
from .base_coder import Coder
from . import utils, helpers as h
from .. import sibling
from ..shared.io import read_file
from .star_mod import *
from ....escaped import ext
from .... import esc_alias
"""
    signals = extract_source_signals("aider/coders/editblock_coder.py", "core", code)
    imp_sigs = [s for s in signals if s.subcategory == "interfaces.imports"]
    assert len(imp_sigs) == 1
    assert imp_sigs[0].data == {
        "imports": [
            "....esc_alias",
            "....escaped",
            "aider.coders.base_coder",
            "aider.coders.helpers",
            "aider.coders.star_mod",
            "aider.coders.utils",
            "aider.shared.io",
            "aider.sibling",
        ]
    }


def test_extract_source_signals_relative_star_import_without_module_omits_imports_signal() -> None:
    signals = extract_source_signals("aider/coders/star_only.py", "core", "from . import *\n")
    assert [s.subcategory for s in signals] == ["interfaces.modules"]


def test_extract_source_signals_lazy_imports_in_functions_and_methods() -> None:
    code = """\
def run_eval():
    import json
    from sweagent.run.hooks.swe_bench_evaluate import SweBenchEvaluate

    def nested_helper():
        import asyncio
        return asyncio

    return json, SweBenchEvaluate, nested_helper

class Runner:
    def execute(self):
        import pathlib
        import json
        return pathlib, json

    async def execute_async(self):
        from functools import partial
        return partial
"""
    signals = extract_source_signals("sweagent/run/runner.py", "core", code)
    assert [s.subcategory for s in signals] == [
        "interfaces.modules",
        "interfaces.public_api",
        "interfaces.imports",
    ]
    # Nested function is not counted in func_count or public_api
    assert signals[0].data["func_count"] == 3
    assert signals[0].data["public_count"] == 2
    assert signals[1].data == {
        "symbols": ["def run_eval()", "class Runner"],
    }
    assert signals[2].data == {
        "imports": [
            "asyncio",
            "functools",
            "json",
            "pathlib",
            "sweagent.run.hooks.swe_bench_evaluate",
        ]
    }


def test_extract_source_signals_lazy_imports_in_conditional_and_try_blocks() -> None:
    code = """\
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from typing import Protocol
    import collections.abc

try:
    import ujson as json_mod
except ImportError:
    import json as json_mod

def maybe_load(flag):
    if flag:
        from functools import lru_cache
        return lru_cache
    return None
"""
    signals = extract_source_signals("zhiyi/loader.py", "core", code)
    imp_sigs = [s for s in signals if s.subcategory == "interfaces.imports"]
    assert len(imp_sigs) == 1
    assert imp_sigs[0].data == {
        "imports": [
            "collections.abc",
            "functools",
            "json",
            "typing",
            "ujson",
        ]
    }


def test_extract_source_signals_lazy_relative_imports_in_functions_and_methods() -> None:
    code = """\
def load_coder():
    from .base_coder import Coder
    from . import utils, helpers as h
    from . import *
    return Coder, utils, h

class EditRunner:
    def run(self):
        from ..shared.io import read_file
        if True:
            from .. import sibling
        try:
            from ....escaped import ext
        except ImportError:
            ext = None
        return read_file, sibling, ext
"""
    signals = extract_source_signals("aider/coders/editblock_coder.py", "core", code)
    imp_sigs = [s for s in signals if s.subcategory == "interfaces.imports"]
    assert len(imp_sigs) == 1
    assert imp_sigs[0].data == {
        "imports": [
            "....escaped",
            "aider.coders.base_coder",
            "aider.coders.helpers",
            "aider.coders.utils",
            "aider.shared.io",
            "aider.sibling",
        ]
    }


def test_extract_source_signals_only_lazy_relative_star_import_omits_imports_signal() -> None:
    code = """\
def f():
    from . import *
"""
    signals = extract_source_signals("aider/coders/star_lazy.py", "core", code)
    assert [s.subcategory for s in signals] == [
        "interfaces.modules",
        "interfaces.public_api",
    ]


def test_extract_source_signals_empty_python_file() -> None:
    signals = extract_source_signals("examples/empty.py", "examples", "")
    assert len(signals) == 1
    sig = signals[0]
    assert sig.subcategory == "interfaces.modules"
    assert sig.scope == "examples"
    assert sig.status == "verified"
    assert sig.data == {"loc": 0, "public_count": 0, "func_count": 0, "max_cc": 0}


def test_extract_source_signals_threshold_boundary_and_docs_scope() -> None:
    code = "def f(x):\n    if x:\n        return 1\n    return 0\n"
    # cc == 2: below threshold 3 -> no hotspot; at threshold 2 -> 1 hotspot
    below = extract_source_signals("docs/snippet.py", "docs", code, complexity_threshold=3)
    assert all(s.subcategory != "hotspots.complexity" for s in below)

    at_limit = extract_source_signals("docs/snippet.py", "docs", code, complexity_threshold=2)
    hotspots = [s for s in at_limit if s.subcategory == "hotspots.complexity"]
    assert len(hotspots) == 1
    assert hotspots[0].scope == "docs"
    assert hotspots[0].data["symbol"] == "f"
    assert hotspots[0].data["cc"] == 2


# ---------------------------------------------------------------------------
# extract_source_signals: non-Python & SyntaxError fail-closed unknown
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("rel_path", "expected_ext"),
    [
        ("src/lib.rs", ".rs"),
        ("web/app.ts", ".ts"),
        ("Makefile", ""),
        ("dir.v1/Makefile", ""),
    ],
)
def test_extract_source_signals_non_python_fail_closed_unknown(
    rel_path: str, expected_ext: str
) -> None:
    signals = extract_source_signals(rel_path, "core", "fn main() {}")
    assert len(signals) == 1
    sig = signals[0]
    assert sig.category == "hotspots"
    assert sig.subcategory == "hotspots.unparseable"
    assert sig.scope == "core"
    assert sig.status == "unknown"
    assert sig.source_ref == rel_path
    assert sig.data == {"reason": "unsupported_language", "ext": expected_ext}


def test_extract_source_signals_syntax_error_fail_closed_unknown() -> None:
    bad_code = "def broken(:\n    pass\n"
    signals = extract_source_signals("zhiyi/broken.py", "core", bad_code)
    assert len(signals) == 1
    sig = signals[0]
    assert sig.category == "hotspots"
    assert sig.subcategory == "hotspots.unparseable"
    assert sig.scope == "core"
    assert sig.status == "unknown"
    assert sig.source_ref == "zhiyi/broken.py:1"
    assert sig.data["reason"] == "syntax_error"
    assert sig.data["line"] == 1
    assert isinstance(sig.data["msg"], str) and len(sig.data["msg"]) > 0


# ---------------------------------------------------------------------------
# extract_source_signals: fail-closed ValueError cases
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad_path",
    [
        "",
        "/abs/path.py",
        "trailing/slash/",
        "win\\path.py",
        "../escape.py",
        "a/../b.py",
        None,
        123,
    ],
)
def test_extract_source_signals_rejects_bad_rel_path(bad_path: object) -> None:
    with pytest.raises(ValueError):
        extract_source_signals(bad_path, "core", "x = 1")  # type: ignore[arg-type]


@pytest.mark.parametrize("bad_scope", ["tests", "ignored", "unknown", "", None, 123])
def test_extract_source_signals_rejects_bad_scope(bad_scope: object) -> None:
    with pytest.raises(ValueError):
        extract_source_signals("a.py", bad_scope, "x = 1")  # type: ignore[arg-type]


@pytest.mark.parametrize("bad_content", [None, b"x = 1", 123])
def test_extract_source_signals_rejects_non_str_content(bad_content: object) -> None:
    with pytest.raises(ValueError):
        extract_source_signals("a.py", "core", bad_content)  # type: ignore[arg-type]


@pytest.mark.parametrize("bad_threshold", [0, -1, True, False, "10", 2.5, None])
def test_extract_source_signals_rejects_bad_threshold(bad_threshold: object) -> None:
    with pytest.raises(ValueError):
        extract_source_signals("a.py", "core", "x = 1", complexity_threshold=bad_threshold)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# extract_test_references
# ---------------------------------------------------------------------------


def test_extract_test_references_imports_dotted_strings_and_cli_entrypoints() -> None:
    long_dotted = ".".join(["segment"] * 15)  # > 80 chars
    assert len(long_dotted) > 80
    code = f"""\
import alpha.beta.gamma
from zhiyi.cli.main import run_cli, Helper
from . import local_helper

def test_something():
    target = "zhiyi.core.engine"
    ignored_plain = "not_dotted"
    ignored_url = "https://example.com"
    ignored_long = "{long_dotted}"
    cmd = ["zhiyi-cli", "--help"]
    return target, ignored_plain, ignored_url, ignored_long, cmd
"""
    refs = extract_test_references(
        "tests/test_cli.py", code, cli_entrypoints=("zhiyi-cli", "unused-cli")
    )
    assert isinstance(refs, tuple)
    assert refs == tuple(sorted(set(refs)))
    assert "alpha.beta.gamma" in refs
    assert "gamma" in refs
    assert "zhiyi.cli.main" in refs
    assert "main" in refs
    assert "run_cli" in refs
    assert "Helper" in refs
    assert "local_helper" in refs
    assert "zhiyi.core.engine" in refs
    assert "zhiyi-cli" in refs
    assert "not_dotted" not in refs
    assert "https://example.com" not in refs
    assert long_dotted not in refs
    assert "unused-cli" not in refs


def test_extract_test_references_syntax_error_returns_empty_tuple() -> None:
    refs = extract_test_references("tests/test_bad.py", "def broken(:\n    pass\n")
    assert refs == ()


@pytest.mark.parametrize(
    ("rel_path", "content", "cli_entrypoints"),
    [
        ("", "import os", ()),
        ("../test.py", "import os", ()),
        ("tests/test_a.py", None, ()),
        ("tests/test_a.py", "import os", ["zhiyi-cli"]),
        ("tests/test_a.py", "import os", ("",)),
        ("tests/test_a.py", "import os", (123,)),
    ],
)
def test_extract_test_references_fail_closed_value_error(
    rel_path: object, content: object, cli_entrypoints: object
) -> None:
    with pytest.raises(ValueError):
        extract_test_references(rel_path, content, cli_entrypoints)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# find_unreferenced_core_modules
# ---------------------------------------------------------------------------


def test_find_unreferenced_core_modules_matching_rules_and_skips() -> None:
    core_paths = (
        "zhiyi/__init__.py",
        "__init__.py",
        "zhiyi/README.md",
        "zhiyi/direct_dotted.py",
        "zhiyi/by_stem.py",
        "zhiyi/by_prefix.py",
        "zhiyi/by_suffix.py",
        "zhiyi/by_test_filename.py",
        "zhiyi/cli/main.py",
        "zhiyi/cli/sub.py",
        "zhiyi/orphan_one.py",
        "zhiyi/orphan_two.py",
    )
    test_paths = ("tests/test_BY_TEST_FILENAME.py",)
    all_refs = frozenset(
        {
            "zhiyi.direct_dotted",
            "by_stem",
            "zhiyi.by_prefix.some_func",
            "other.pkg.by_suffix",
            "zhiyi-cli",
        }
    )
    cli_map = {
        "zhiyi-cli": "zhiyi.cli.main.entry",
        "unused-cli": "zhiyi.orphan_two",
    }

    signals = find_unreferenced_core_modules(
        core_paths, test_paths, all_refs, cli_module_map=cli_map
    )
    assert [s.source_ref for s in signals] == [
        "zhiyi/cli/sub.py",
        "zhiyi/orphan_one.py",
        "zhiyi/orphan_two.py",
    ]
    first = signals[0]
    assert first.category == "verification"
    assert first.subcategory == "verification.unreferenced_modules"
    assert first.scope == "core"
    assert first.status == "gap"
    assert first.data == {"module": "zhiyi/cli/sub.py", "dotted": "zhiyi.cli.sub"}


def test_find_unreferenced_core_modules_cli_map_parent_and_exact_and_set_input() -> None:
    core_paths = ("zhiyi/cli/main.py", "zhiyi/cli/runner.py")
    # Accepts mutable set[str] as well as frozenset[str]
    all_refs = {"zhiyi-cli", "runner-cli"}
    cli_map = {
        "zhiyi-cli": "zhiyi.cli",          # dotted.startswith(target_dotted + ".")
        "runner-cli": "zhiyi.cli.runner",  # dotted == target_dotted
    }
    signals = find_unreferenced_core_modules(core_paths, (), all_refs, cli_module_map=cli_map)
    assert signals == ()


def test_find_unreferenced_core_modules_exempts_dunder_main() -> None:
    core_paths = (
        "__main__.py",
        "zhiyi/__main__.py",
        "zhiyi/cli/__main__.py",
        "zhiyi/not___main__.py",
        "__main__/helper.py",
    )
    signals = find_unreferenced_core_modules(core_paths, (), frozenset())
    assert [s.source_ref for s in signals] == [
        "zhiyi/not___main__.py",
        "__main__/helper.py",
    ]


def test_find_unreferenced_core_modules_core_imported_modules_prevents_false_positives() -> None:
    core_paths = (
        "zhiyi/test_covered.py",
        "zhiyi/utils/log.py",
        "zhiyi/legacy.py",
        "zhiyi/adapters/db.py",
        "zhiyi/helpers/fmt.py",
        "zhiyi/cli/dispatch.py",
        "zhiyi/truly_dead.py",
    )
    # Mutable set[str] for all_test_refs combined with frozenset[str] core_imported_modules
    all_test_refs = {"zhiyi.test_covered"}
    core_imported = frozenset(
        {
            "zhiyi.utils.log",          # exact dotted match
            "legacy",                   # stem match
            "zhiyi.adapters.db.conn",   # prefix match (dotted + ".")
            "other.pkg.fmt",            # suffix match ("." + stem)
            "dispatch-cli",             # CLI entrypoint match via effective_refs
        }
    )
    cli_map = {"dispatch-cli": "zhiyi.cli.dispatch"}

    signals = find_unreferenced_core_modules(
        core_paths,
        (),
        all_test_refs,
        cli_module_map=cli_map,
        core_imported_modules=core_imported,
    )
    assert len(signals) == 1
    sig = signals[0]
    assert sig.category == "verification"
    assert sig.subcategory == "verification.unreferenced_modules"
    assert sig.scope == "core"
    assert sig.status == "gap"
    assert sig.source_ref == "zhiyi/truly_dead.py"
    assert sig.data == {"module": "zhiyi/truly_dead.py", "dotted": "zhiyi.truly_dead"}


def test_find_unreferenced_core_modules_backward_compatibility_omitted_core_imported() -> None:
    core_paths = ("zhiyi/used.py", "zhiyi/unused.py")
    all_test_refs = frozenset({"zhiyi.used"})

    omitted_three_args = find_unreferenced_core_modules(core_paths, (), all_test_refs)
    omitted_four_args = find_unreferenced_core_modules(
        core_paths, (), all_test_refs, cli_module_map=None
    )
    explicit_empty_kw = find_unreferenced_core_modules(
        core_paths, (), all_test_refs, cli_module_map=None, core_imported_modules=frozenset()
    )
    explicit_positional = find_unreferenced_core_modules(
        core_paths, (), all_test_refs, None, frozenset({"zhiyi.unused"})
    )

    assert [s.source_ref for s in omitted_three_args] == ["zhiyi/unused.py"]
    assert omitted_three_args == omitted_four_args == explicit_empty_kw
    assert explicit_positional == ()


@pytest.mark.parametrize(
    ("core_paths", "test_paths", "all_refs", "cli_map"),
    [
        (["zhiyi/a.py"], (), frozenset(), None),
        (("../bad.py",), (), frozenset(), None),
        (("zhiyi/a.py",), ["tests/t.py"], frozenset(), None),
        (("zhiyi/a.py",), ("/abs/t.py",), frozenset(), None),
        (("zhiyi/a.py",), (), ["ref"], None),
        (("zhiyi/a.py",), (), frozenset({""}), None),
        (("zhiyi/a.py",), (), {123}, None),
        (("zhiyi/a.py",), (), frozenset(), [("k", "v")]),
        (("zhiyi/a.py",), (), frozenset(), {"": "zhiyi.a"}),
        (("zhiyi/a.py",), (), frozenset(), {"cli": ""}),
        (("zhiyi/a.py",), (), frozenset(), {"cli": 123}),
    ],
)
def test_find_unreferenced_core_modules_fail_closed_value_error(
    core_paths: object, test_paths: object, all_refs: object, cli_map: object
) -> None:
    with pytest.raises(ValueError):
        find_unreferenced_core_modules(
            core_paths, test_paths, all_refs, cli_module_map=cli_map  # type: ignore[arg-type]
        )


@pytest.mark.parametrize(
    "bad_core_imported",
    [
        {"zhiyi.legacy"},
        ["zhiyi.legacy"],
        ("zhiyi.legacy",),
        None,
        "zhiyi.legacy",
        {"zhiyi.legacy": True},
        frozenset({123}),
        frozenset({"zhiyi.legacy", None}),
        frozenset({""}),
        frozenset({b"zhiyi.legacy"}),
    ],
)
def test_find_unreferenced_core_modules_rejects_invalid_core_imported_modules(
    bad_core_imported: object,
) -> None:
    with pytest.raises(ValueError):
        find_unreferenced_core_modules(
            ("zhiyi/legacy.py",),
            (),
            frozenset(),
            core_imported_modules=bad_core_imported,  # type: ignore[arg-type]
        )


# ---------------------------------------------------------------------------
# extract_source_signals: v2.1 pure single-file import syntax details
# ---------------------------------------------------------------------------


def test_v21_include_import_details_false_preserves_v20_data() -> None:
    code = """\
import os, pkg.sub as sub_alias
from zhiyi.sandbox import backend as sb, SandboxError
from . import helper
"""
    default_sigs = extract_source_signals("zhiyi/runner.py", "core", code)
    explicit_false_sigs = extract_source_signals(
        "zhiyi/runner.py", "core", code, include_import_details=False
    )

    assert default_sigs == explicit_false_sigs
    imp_sigs = [s for s in explicit_false_sigs if s.subcategory == "interfaces.imports"]
    assert len(imp_sigs) == 1
    assert imp_sigs[0].data == {
        "imports": ["os", "pkg.sub", "zhiyi.helper", "zhiyi.sandbox"]
    }
    assert "direct_imports" not in imp_sigs[0].data
    assert "from_imports" not in imp_sigs[0].data


@pytest.mark.parametrize(
    ("rel_path", "code"),
    [
        (
            "zhiyi/app.py",
            (
                "import os\n"
                "import a, b.c as bc\n"
                "from zhiyi.sandbox import backend as sb, SandboxError\n"
                "from zhiyi.sandbox import *\n"
            ),
        ),
        (
            "zhiyi/sandbox/runner.py",
            (
                "from . import backend\n"
                "from .sub import worker as w\n"
                "from ..utils import io\n"
                "def lazy():\n"
                "    import json as js\n"
                "    from .extra import helper\n"
                "    return js, helper\n"
            ),
        ),
        (
            "pkg/rel.py",
            (
                "from .. import nothing\n"
                "from ...x import y\n"
                "from .... import esc_alias\n"
            ),
        ),
        (
            "foo.py",
            "from . import x\n",
        ),
    ],
)
def test_v21_zero_fact_id_churn_between_false_and_true(
    rel_path: str, code: str
) -> None:
    sigs_false = extract_source_signals(
        rel_path, "core", code, include_import_details=False
    )
    sigs_true = extract_source_signals(
        rel_path, "core", code, include_import_details=True
    )

    assert [s.subcategory for s in sigs_true] == [s.subcategory for s in sigs_false]
    imp_false = next(s for s in sigs_false if s.subcategory == "interfaces.imports")
    imp_true = next(s for s in sigs_true if s.subcategory == "interfaces.imports")

    assert imp_true.data["imports"] == imp_false.data["imports"]
    assert imp_true.summary == imp_false.summary
    assert imp_true.join_keys == imp_false.join_keys
    assert imp_true.raw_fingerprint_input == imp_false.raw_fingerprint_input


def test_v21_direct_imports_captures_ast_import_only() -> None:
    code = """\
import a, b.c as bc
import a
from zhiyi.sandbox import backend as sb, SandboxError
from collections import Counter
"""
    sigs = extract_source_signals(
        "zhiyi/app.py", "core", code, include_import_details=True
    )
    imp_sig = next(s for s in sigs if s.subcategory == "interfaces.imports")
    assert imp_sig.data["direct_imports"] == ["a", "b.c"]
    assert "zhiyi.sandbox" not in imp_sig.data["direct_imports"]
    assert "collections" not in imp_sig.data["direct_imports"]


def test_v21_from_imports_absolute_star_relative_and_lazy() -> None:
    code = """\
from zhiyi.sandbox import backend as sb, SandboxError
from zhiyi.sandbox import *
from . import backend
from .sandbox import backend as sb2

def lazy_loader():
    import json as j
    from .sandbox import Runner
    from zhiyi.utils import fmt as f
    return j, Runner, f
"""
    sigs = extract_source_signals(
        "zhiyi/runner.py", "core", code, include_import_details=True
    )
    imp_sig = next(s for s in sigs if s.subcategory == "interfaces.imports")

    assert imp_sig.data["imports"] == [
        "json",
        "zhiyi.backend",
        "zhiyi.sandbox",
        "zhiyi.utils",
    ]
    assert imp_sig.data["direct_imports"] == ["json"]
    assert imp_sig.data["from_imports"] == {
        "zhiyi": ["backend"],
        "zhiyi.sandbox": ["*", "Runner", "SandboxError", "backend"],
        "zhiyi.utils": ["fmt"],
    }
    assert list(imp_sig.data["from_imports"].keys()) == sorted(
        imp_sig.data["from_imports"].keys()
    )


def test_v21_escaped_and_root_relative_imports_preserve_v20_and_omit_dot_keys() -> None:
    # pkg/rel.py: `from .. import nothing` -> v2.0 imports=["nothing"], base=".." omitted
    sigs_pkg_parent = extract_source_signals(
        "pkg/rel.py", "core", "from .. import nothing\n", include_import_details=True
    )
    imp_pkg_parent = next(
        s for s in sigs_pkg_parent if s.subcategory == "interfaces.imports"
    )
    assert imp_pkg_parent.data == {
        "imports": ["nothing"],
        "direct_imports": [],
        "from_imports": {},
    }

    # foo.py: `from . import x` -> v2.0 imports=["x"], base="." omitted
    sigs_root = extract_source_signals(
        "foo.py", "core", "from . import x\n", include_import_details=True
    )
    imp_root = next(s for s in sigs_root if s.subcategory == "interfaces.imports")
    assert imp_root.data == {
        "imports": ["x"],
        "direct_imports": [],
        "from_imports": {},
    }

    # pkg/rel.py: `from ...x import y` -> v2.0 imports=["...x"], base="...x" omitted
    sigs_escaped = extract_source_signals(
        "pkg/rel.py", "core", "from ...x import y\n", include_import_details=True
    )
    imp_escaped = next(s for s in sigs_escaped if s.subcategory == "interfaces.imports")
    assert imp_escaped.data == {
        "imports": ["...x"],
        "direct_imports": [],
        "from_imports": {},
    }

    # foo.py: `from . import *` -> v2.0 emits no interfaces.imports signal at all
    sigs_star = extract_source_signals(
        "foo.py", "core", "from . import *\n", include_import_details=True
    )
    assert [s.subcategory for s in sigs_star] == ["interfaces.modules"]


@pytest.mark.parametrize("bad_flag", [1, 0, "true", "false", None, [], {}])
def test_v21_rejects_invalid_include_import_details(bad_flag: object) -> None:
    with pytest.raises(ValueError, match="include_import_details must be a bool"):
        extract_source_signals(
            "zhiyi/app.py",
            "core",
            "import os\n",
            include_import_details=bad_flag,  # type: ignore[arg-type]
        )
    # Also fails closed upfront before non-Python / syntax-error branches
    with pytest.raises(ValueError, match="include_import_details must be a bool"):
        extract_source_signals(
            "src/lib.rs",
            "core",
            "fn main() {}",
            include_import_details=bad_flag,  # type: ignore[arg-type]
        )
