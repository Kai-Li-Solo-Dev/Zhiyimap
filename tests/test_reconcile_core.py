"""Grading test suite for Unit 8: reconcile_core (v2.0)."""

from __future__ import annotations

from dataclasses import FrozenInstanceError, dataclass
import hashlib
import json
from types import SimpleNamespace

import pytest

from reconcile_core import (
    ALLOWED_SCOPES,
    ALLOWED_STATUSES,
    CATALOG_SCHEMA_VERSION,
    Fact,
    compute_fingerprint,
    normalize_raw_signal,
    reconcile_catalog,
)


@dataclass(frozen=True)
class _RawSignalObj:
    category: str
    subcategory: str
    scope: str
    status: str
    source_ref: str
    summary: str
    join_keys: tuple[str, ...]
    raw_fingerprint_input: str
    data: dict[str, object]


def _make_raw_dict(
    *,
    category: str = "hotspots",
    subcategory: str = "hotspots.complexity",
    scope: str = "core",
    status: str = "verified",
    source_ref: str = "src/app.py:10",
    summary: str = "High cyclomatic complexity",
    join_keys: list[str] | tuple[str, ...] = ("src/app.py", "run"),
    raw_fingerprint_input: str = "hotspots.complexity|src/app.py|run",
    data: dict[str, object] | None = None,
) -> dict[str, object]:
    return {
        "category": category,
        "subcategory": subcategory,
        "scope": scope,
        "status": status,
        "source_ref": source_ref,
        "summary": summary,
        "join_keys": list(join_keys),
        "raw_fingerprint_input": raw_fingerprint_input,
        "data": {} if data is None else dict(data),
    }


def _expected_fp(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


# ---------------------------------------------------------------------------
# Constants & Fact dataclass
# ---------------------------------------------------------------------------


def test_public_constants() -> None:
    assert ALLOWED_SCOPES == frozenset({"core", "tests", "examples", "docs"})
    assert ALLOWED_STATUSES == frozenset({"verified", "conflict", "gap", "stale", "unknown"})
    assert CATALOG_SCHEMA_VERSION == "1.0"


def test_fact_is_frozen_and_to_dict_is_json_safe_and_isolated() -> None:
    original_data: dict[str, object] = {"cc": 14, "path": "src/a.py"}
    fact = Fact(
        fact_id="hotspots.complexity:abcdef012345",
        category="hotspots",
        subcategory="hotspots.complexity",
        scope="core",
        status="verified",
        source_ref="src/a.py:1",
        summary="Complex function",
        fingerprint="abcdef012345",
        join_keys=("src/a.py", "fn"),
        data=original_data,
    )

    with pytest.raises(FrozenInstanceError):
        fact.scope = "tests"  # type: ignore[misc]

    as_dict = fact.to_dict()
    assert set(as_dict.keys()) == {
        "fact_id",
        "category",
        "subcategory",
        "scope",
        "status",
        "source_ref",
        "summary",
        "fingerprint",
        "join_keys",
        "data",
    }
    assert as_dict["join_keys"] == ["src/a.py", "fn"]
    assert isinstance(as_dict["join_keys"], list)
    assert as_dict["data"] == {"cc": 14, "path": "src/a.py"}
    assert as_dict["data"] is not fact.data

    as_dict["data"]["cc"] = 999  # type: ignore[index]
    assert fact.data["cc"] == 14
    json.dumps(as_dict)


# ---------------------------------------------------------------------------
# compute_fingerprint
# ---------------------------------------------------------------------------


def test_compute_fingerprint_matches_sha256_prefix_and_preserves_exact_input() -> None:
    sample = "reconcile.core_gaps|hotspot_x_churn|src/core/engine.py"
    fp = compute_fingerprint(sample)
    assert fp == _expected_fp(sample)
    assert len(fp) == 12
    assert fp == fp.lower()

    # Exact string (including surrounding spaces or unicode) must be hashed verbatim
    padded = "  alpha  "
    assert compute_fingerprint(padded) == _expected_fp(padded)
    assert compute_fingerprint(padded) != compute_fingerprint("alpha")

    unicode_input = "模組|src/核心.py"
    assert compute_fingerprint(unicode_input) == _expected_fp(unicode_input)


@pytest.mark.parametrize("bad_input", ["", "   ", "\t\n", None, 123, b"abc", ["a"]])
def test_compute_fingerprint_rejects_invalid_inputs(bad_input: object) -> None:
    with pytest.raises(ValueError):
        compute_fingerprint(bad_input)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# normalize_raw_signal (dict, dataclass, SimpleNamespace, fail-closed errors)
# ---------------------------------------------------------------------------


def test_normalize_raw_signal_from_dict() -> None:
    raw_data: dict[str, object] = {"cc": 11, "path": "src/app.py"}
    raw = _make_raw_dict(join_keys=["src/app.py", "run"], data=raw_data)

    fact = normalize_raw_signal(raw)
    expected_fp = _expected_fp("hotspots.complexity|src/app.py|run")

    assert isinstance(fact, Fact)
    assert fact.fingerprint == expected_fp
    assert fact.fact_id == f"hotspots.complexity:{expected_fp}"
    assert fact.join_keys == ("src/app.py", "run")
    assert fact.data == {"cc": 11, "path": "src/app.py"}

    # Mutating caller dict does not mutate stored fact.data
    raw_data["cc"] = 99
    assert fact.data["cc"] == 11


def test_normalize_raw_signal_from_dataclass_and_simplenamespace() -> None:
    obj = _RawSignalObj(
        category="git",
        subcategory="git.churn",
        scope="core",
        status="verified",
        source_ref="src/app.py",
        summary="20 commits",
        join_keys=("src/app.py",),
        raw_fingerprint_input="git.churn|src/app.py",
        data={"commit_count": 20},
    )
    ns = SimpleNamespace(
        category="git",
        subcategory="git.churn",
        scope="core",
        status="verified",
        source_ref="src/app.py",
        summary="20 commits",
        join_keys=["src/app.py"],
        raw_fingerprint_input="git.churn|src/app.py",
        data={"commit_count": 20},
    )

    f_obj = normalize_raw_signal(obj)
    f_ns = normalize_raw_signal(ns)
    assert f_obj == f_ns
    assert f_obj.fact_id == f"git.churn:{_expected_fp('git.churn|src/app.py')}"


def test_normalize_raw_signal_allows_empty_join_keys() -> None:
    fact_list = normalize_raw_signal(_make_raw_dict(join_keys=[]))
    fact_tuple = normalize_raw_signal(_make_raw_dict(join_keys=()))
    assert fact_list.join_keys == ()
    assert fact_tuple.join_keys == ()


@pytest.mark.parametrize(
    "missing_field",
    [
        "category",
        "subcategory",
        "scope",
        "status",
        "source_ref",
        "summary",
        "join_keys",
        "raw_fingerprint_input",
        "data",
    ],
)
def test_normalize_raw_signal_missing_field_dict_and_object(missing_field: str) -> None:
    raw_dict = _make_raw_dict()
    del raw_dict[missing_field]
    with pytest.raises(ValueError):
        normalize_raw_signal(raw_dict)

    ns_kwargs = _make_raw_dict()
    del ns_kwargs[missing_field]
    with pytest.raises(ValueError):
        normalize_raw_signal(SimpleNamespace(**ns_kwargs))


@pytest.mark.parametrize("bad_raw", [None, 42, "not-a-signal", ["list"]])
def test_normalize_raw_signal_non_mapping_non_signal_object(bad_raw: object) -> None:
    with pytest.raises(ValueError):
        normalize_raw_signal(bad_raw)


@pytest.mark.parametrize(
    "field_name",
    ["category", "subcategory", "source_ref", "summary", "raw_fingerprint_input"],
)
@pytest.mark.parametrize("bad_value", ["", "   ", "\n", None, 123])
def test_normalize_raw_signal_rejects_invalid_required_strings(
    field_name: str, bad_value: object
) -> None:
    raw = _make_raw_dict()
    raw[field_name] = bad_value
    with pytest.raises(ValueError):
        normalize_raw_signal(raw)


@pytest.mark.parametrize("bad_scope", ["prod", "CORE", "", None, 1])
def test_normalize_raw_signal_rejects_invalid_scope(bad_scope: object) -> None:
    raw = _make_raw_dict()
    raw["scope"] = bad_scope
    with pytest.raises(ValueError):
        normalize_raw_signal(raw)


@pytest.mark.parametrize("bad_status", ["ok", "VERIFIED", "", None, 0])
def test_normalize_raw_signal_rejects_invalid_status(bad_status: object) -> None:
    raw = _make_raw_dict()
    raw["status"] = bad_status
    with pytest.raises(ValueError):
        normalize_raw_signal(raw)


@pytest.mark.parametrize(
    "bad_join_keys",
    ["src/app.py", {"src/app.py"}, 123, None, ["ok", 1], ("ok", None)],
)
def test_normalize_raw_signal_rejects_invalid_join_keys(bad_join_keys: object) -> None:
    raw = _make_raw_dict()
    raw["join_keys"] = bad_join_keys
    with pytest.raises(ValueError):
        normalize_raw_signal(raw)


@pytest.mark.parametrize("bad_data", [None, [], "{}", 123, ("a", 1)])
def test_normalize_raw_signal_rejects_non_dict_data(bad_data: object) -> None:
    raw = _make_raw_dict()
    raw["data"] = bad_data
    with pytest.raises(ValueError):
        normalize_raw_signal(raw)


# ---------------------------------------------------------------------------
# Deduplication & #2/#3 collision disambiguation
# ---------------------------------------------------------------------------


def test_exact_deduplication_keeps_first_by_deterministic_sort() -> None:
    sig_z = _make_raw_dict(summary="Zeta summary")
    sig_a = _make_raw_dict(summary="Alpha summary")
    sig_m = _make_raw_dict(summary="Mid summary")

    cat1 = reconcile_catalog([sig_z, sig_a, sig_m])
    cat2 = reconcile_catalog([sig_m, sig_z, sig_a])

    assert cat1 == cat2
    assert cat1["summary"]["total_facts"] == 1  # type: ignore[index]
    facts_by_id = cat1["facts_by_id"]
    assert isinstance(facts_by_id, dict)
    only_fact = next(iter(facts_by_id.values()))
    assert only_fact["summary"] == "Alpha summary"  # type: ignore[index]


def test_collision_disambiguation_assigns_hash_2_and_hash_3_deterministically() -> None:
    shared_fp_input = "same-fp-payload"
    fp = _expected_fp(shared_fp_input)

    s1 = _make_raw_dict(
        scope="core",
        source_ref="src/c.py:1",
        summary="third",
        raw_fingerprint_input=shared_fp_input,
    )
    s2 = _make_raw_dict(
        scope="core",
        source_ref="src/a.py:1",
        summary="first",
        raw_fingerprint_input=shared_fp_input,
    )
    s3 = _make_raw_dict(
        scope="tests",
        source_ref="tests/b.py:1",
        summary="second-scope",
        raw_fingerprint_input=shared_fp_input,
    )

    cat_fwd = reconcile_catalog([s1, s2, s3])
    cat_rev = reconcile_catalog([s3, s2, s1])
    assert cat_fwd == cat_rev

    facts_by_id = cat_fwd["facts_by_id"]
    assert isinstance(facts_by_id, dict)
    expected_ids = [
        f"hotspots.complexity:{fp}",
        f"hotspots.complexity:{fp}#2",
        f"hotspots.complexity:{fp}#3",
    ]
    assert list(facts_by_id.keys()) == sorted(expected_ids)
    # Deterministic sort order by (subcategory, scope, source_ref, fingerprint, summary):
    # ("core", "src/a.py:1") < ("core", "src/c.py:1") < ("tests", "tests/b.py:1")
    assert facts_by_id[f"hotspots.complexity:{fp}"]["source_ref"] == "src/a.py:1"  # type: ignore[index]
    assert facts_by_id[f"hotspots.complexity:{fp}#2"]["source_ref"] == "src/c.py:1"  # type: ignore[index]
    assert facts_by_id[f"hotspots.complexity:{fp}#3"]["source_ref"] == "tests/b.py:1"  # type: ignore[index]


# ---------------------------------------------------------------------------
# Cross-category reconciliation rules
# ---------------------------------------------------------------------------


def test_rule_a_hotspot_x_churn_core_only_and_path_fallback() -> None:
    signals = [
        # Core file matched via data["path"] and source_ref fallback
        _make_raw_dict(
            category="hotspots",
            subcategory="hotspots.complexity",
            scope="core",
            status="verified",
            source_ref="src/engine.py:12",
            summary="fn_a cc=12",
            raw_fingerprint_input="hs|src/engine.py|fn_a",
            data={"cc": 12},  # no data["path"] -> falls back to source_ref.split(":", 1)[0]
        ),
        _make_raw_dict(
            category="hotspots",
            subcategory="hotspots.complexity",
            scope="core",
            status="verified",
            source_ref="src/engine.py:88",
            summary="fn_b cc=19",
            raw_fingerprint_input="hs|src/engine.py|fn_b",
            data={"path": "src/engine.py", "cyclomatic_complexity": 19},
        ),
        _make_raw_dict(
            category="git",
            subcategory="git.churn",
            scope="core",
            status="verified",
            source_ref="src/engine.py",
            summary="27 commits",
            raw_fingerprint_input="churn|src/engine.py",
            data={"path": "src/engine.py", "commit_count": 27},
        ),
        # Non-core file must NOT trigger Rule A
        _make_raw_dict(
            category="hotspots",
            subcategory="hotspots.complexity",
            scope="tests",
            status="verified",
            source_ref="tests/test_engine.py:5",
            summary="test cc=15",
            raw_fingerprint_input="hs|tests/test_engine.py|t",
            data={"cc": 15},
        ),
        _make_raw_dict(
            category="git",
            subcategory="git.churn",
            scope="tests",
            status="verified",
            source_ref="tests/test_engine.py",
            summary="40 commits",
            raw_fingerprint_input="churn|tests/test_engine.py",
            data={"commit_count": 40},
        ),
    ]

    catalog = reconcile_catalog(signals, repo_name="zhiyi")
    gaps = catalog["subcategories"]["reconcile.core_gaps"]  # type: ignore[index]
    assert len(gaps) == 1

    gap = gaps[0]
    expected_fp = _expected_fp("reconcile.core_gaps|hotspot_x_churn|src/engine.py")
    assert gap["fact_id"] == f"reconcile.core_gaps:{expected_fp}"
    assert gap["category"] == "reconcile"
    assert gap["subcategory"] == "reconcile.core_gaps"
    assert gap["scope"] == "core"
    assert gap["status"] == "gap"
    assert gap["source_ref"] == "src/engine.py"
    assert gap["join_keys"] == ["src/engine.py"]
    assert gap["summary"] == (
        "Core hotspot with high churn: src/engine.py (hotspots=2, max_cc=19, commits=27)"
    )

    expected_evidence = sorted(
        [
            f"hotspots.complexity:{_expected_fp('hs|src/engine.py|fn_a')}",
            f"hotspots.complexity:{_expected_fp('hs|src/engine.py|fn_b')}",
            f"git.churn:{_expected_fp('churn|src/engine.py')}",
        ]
    )
    assert gap["data"] == {
        "kind": "hotspot_x_churn",
        "path": "src/engine.py",
        "hotspot_count": 2,
        "max_cc": 19,
        "commit_count": 27,
        "evidence_fact_ids": expected_evidence,
    }


def test_rule_b_hotspot_x_unreferenced_core_only() -> None:
    signals = [
        _make_raw_dict(
            category="hotspots",
            subcategory="hotspots.complexity",
            scope="core",
            status="verified",
            source_ref="src/dead.py:10",
            summary="dead fn cc=16",
            raw_fingerprint_input="hs|src/dead.py|fn",
            data={"path": "src/dead.py", "max_cc": 16},
        ),
        _make_raw_dict(
            category="verification",
            subcategory="verification.unreferenced_modules",
            scope="core",
            status="gap",
            source_ref="src/dead.py",
            summary="Unreferenced module",
            raw_fingerprint_input="unref|src/dead.py",
            data={"path": "src/dead.py"},
        ),
        # Non-core example should be ignored by Rule B
        _make_raw_dict(
            category="hotspots",
            subcategory="hotspots.complexity",
            scope="examples",
            status="verified",
            source_ref="examples/demo.py:1",
            summary="demo cc=12",
            raw_fingerprint_input="hs|examples/demo.py|main",
            data={"cc": 12},
        ),
        _make_raw_dict(
            category="verification",
            subcategory="verification.unreferenced_modules",
            scope="examples",
            status="gap",
            source_ref="examples/demo.py",
            summary="Unreferenced example",
            raw_fingerprint_input="unref|examples/demo.py",
            data={"path": "examples/demo.py"},
        ),
    ]

    catalog = reconcile_catalog(signals)
    gaps = catalog["subcategories"]["reconcile.core_gaps"]  # type: ignore[index]
    assert len(gaps) == 1

    gap = gaps[0]
    expected_fp = _expected_fp("reconcile.core_gaps|hotspot_x_unreferenced|src/dead.py")
    assert gap["fact_id"] == f"reconcile.core_gaps:{expected_fp}"
    assert gap["summary"] == (
        "Core hotspot in unreferenced module: src/dead.py (hotspots=1, max_cc=16)"
    )
    assert gap["data"] == {
        "kind": "hotspot_x_unreferenced",
        "path": "src/dead.py",
        "hotspot_count": 1,
        "max_cc": 16,
        "evidence_fact_ids": sorted(
            [
                f"hotspots.complexity:{_expected_fp('hs|src/dead.py|fn')}",
                f"verification.unreferenced_modules:{_expected_fp('unref|src/dead.py')}",
            ]
        ),
    }


def test_rule_c_spec_x_interface_skipped_when_no_core_arch_specs() -> None:
    signals = [
        # Only non-core (docs) arch_specs.maps and arch_specs.symbols exist (no core ones)
        _make_raw_dict(
            category="arch_specs",
            subcategory="arch_specs.maps",
            scope="docs",
            status="verified",
            source_ref="docs/architecture.md",
            summary="Docs architecture map",
            raw_fingerprint_input="spec|docs/architecture.md",
            data={"path": "docs/architecture.md"},
        ),
        _make_raw_dict(
            category="arch_specs",
            subcategory="arch_specs.symbols",
            scope="docs",
            status="verified",
            source_ref="docs/spec.md",
            summary="Docs symbols",
            raw_fingerprint_input="spec|docs/spec.md",
            data={"symbols": ["other_sym"]},
        ),
        _make_raw_dict(
            category="interfaces",
            subcategory="interfaces.public_api",
            scope="core",
            status="verified",
            source_ref="src/api.py:5",
            summary="Public fn",
            raw_fingerprint_input="api|src/api.py|serve",
            data={"path": "src/api.py", "name": "serve"},
        ),
    ]

    catalog = reconcile_catalog(signals)
    assert catalog["subcategories"]["reconcile.core_gaps"] == []  # type: ignore[index]
    assert catalog["summary"]["core_cross_gaps"] == 0  # type: ignore[index]


def test_v2_spec_less_repo_emits_zero_spec_x_interface_while_preserving_other_gaps() -> None:
    signals = [
        # Completely spec-less repo: NO arch_specs.maps or arch_specs.symbols at all
        _make_raw_dict(
            category="interfaces",
            subcategory="interfaces.public_api",
            scope="core",
            status="verified",
            source_ref="src/service.py",
            summary="Public API for service",
            raw_fingerprint_input="api|src/service.py",
            data={"path": "src/service.py", "symbols": ["def start()", "class Service"]},
        ),
        _make_raw_dict(
            category="interfaces",
            subcategory="interfaces.public_api",
            scope="core",
            status="verified",
            source_ref="src/worker.py",
            summary="Public API for worker",
            raw_fingerprint_input="api|src/worker.py",
            data={"path": "src/worker.py", "name": "run_worker"},
        ),
        # Objective Rules A & B must still fire on a spec-less repo
        _make_raw_dict(
            category="hotspots",
            subcategory="hotspots.complexity",
            scope="core",
            status="verified",
            source_ref="src/worker.py:10",
            summary="Complex worker fn",
            raw_fingerprint_input="hs|src/worker.py|run_worker",
            data={"path": "src/worker.py", "cc": 14},
        ),
        _make_raw_dict(
            category="git",
            subcategory="git.churn",
            scope="core",
            status="verified",
            source_ref="src/worker.py",
            summary="High churn",
            raw_fingerprint_input="churn|src/worker.py",
            data={"path": "src/worker.py", "commit_count": 18},
        ),
        _make_raw_dict(
            category="verification",
            subcategory="verification.unreferenced_modules",
            scope="core",
            status="gap",
            source_ref="src/worker.py",
            summary="Unreferenced worker",
            raw_fingerprint_input="unref|src/worker.py",
            data={"path": "src/worker.py"},
        ),
    ]

    catalog = reconcile_catalog(signals, repo_name="spec-less-repo")
    gaps = catalog["subcategories"]["reconcile.core_gaps"]  # type: ignore[index]
    kinds = {gap["data"]["kind"] for gap in gaps}

    assert "spec_x_interface" not in kinds
    assert kinds == {"hotspot_x_churn", "hotspot_x_unreferenced"}
    assert len(gaps) == 2
    assert catalog["summary"]["core_cross_gaps"] == 2  # type: ignore[index]


def test_v2_core_arch_specs_maps_activates_spec_x_interface_detection() -> None:
    signals = [
        # Core arch_specs.maps present (even without arch_specs.symbols)
        _make_raw_dict(
            category="arch_specs",
            subcategory="arch_specs.maps",
            scope="core",
            status="verified",
            source_ref="ARCHITECTURE.md",
            summary="Core architecture map",
            raw_fingerprint_input="spec|ARCHITECTURE.md",
            data={"path": "ARCHITECTURE.md"},
        ),
        _make_raw_dict(
            category="interfaces",
            subcategory="interfaces.public_api",
            scope="core",
            status="verified",
            source_ref="src/unlisted.py",
            summary="Unlisted core module",
            raw_fingerprint_input="api|src/unlisted.py",
            data={"path": "src/unlisted.py", "symbols": ["def expose()"]},
        ),
    ]

    catalog = reconcile_catalog(signals, repo_name="mapped-repo")
    gaps = catalog["subcategories"]["reconcile.core_gaps"]  # type: ignore[index]
    assert len(gaps) == 1

    gap = gaps[0]
    expected_fp = _expected_fp("reconcile.core_gaps|spec_x_interface|src/unlisted.py")
    assert gap["fact_id"] == f"reconcile.core_gaps:{expected_fp}"
    assert gap["source_ref"] == "src/unlisted.py"
    assert gap["join_keys"] == ["src/unlisted.py", "expose"]
    assert gap["data"] == {
        "kind": "spec_x_interface",
        "path": "src/unlisted.py",
        "public_symbols": ["expose"],
        "evidence_fact_ids": [f"interfaces.public_api:{_expected_fp('api|src/unlisted.py')}"],
    }


def test_v2_core_arch_specs_maps_and_symbols_detects_missing_module_gaps() -> None:
    signals = [
        _make_raw_dict(
            category="arch_specs",
            subcategory="arch_specs.maps",
            scope="core",
            status="verified",
            source_ref="docs/arch/map.md",
            summary="Core architecture map",
            raw_fingerprint_input="spec|docs/arch/map.md",
            data={"path": "docs/arch/map.md"},
        ),
        _make_raw_dict(
            category="arch_specs",
            subcategory="arch_specs.symbols",
            scope="core",
            status="verified",
            source_ref="docs/arch/map.md",
            summary="Core architecture symbols",
            raw_fingerprint_input="spec|docs/arch/map.md|symbols",
            data={"symbols": ["src/covered.py"]},
        ),
        _make_raw_dict(
            category="interfaces",
            subcategory="interfaces.public_api",
            scope="core",
            status="verified",
            source_ref="src/covered.py",
            summary="Covered API",
            raw_fingerprint_input="api|src/covered.py",
            data={"path": "src/covered.py", "symbols": ["def ok()"]},
        ),
        _make_raw_dict(
            category="interfaces",
            subcategory="interfaces.public_api",
            scope="core",
            status="verified",
            source_ref="src/missing.py",
            summary="Missing API",
            raw_fingerprint_input="api|src/missing.py",
            data={"path": "src/missing.py", "symbols": ["def hidden()"]},
        ),
    ]

    catalog = reconcile_catalog(signals, repo_name="specced-repo")
    gaps = catalog["subcategories"]["reconcile.core_gaps"]  # type: ignore[index]
    assert len(gaps) == 1
    assert gaps[0]["data"]["kind"] == "spec_x_interface"
    assert gaps[0]["source_ref"] == "src/missing.py"
    assert gaps[0]["data"]["public_symbols"] == ["hidden"]
    assert catalog["summary"]["core_cross_gaps"] == 1  # type: ignore[index]


def test_rule_c_spec_x_interface_matching_via_path_module_and_symbol() -> None:
    signals = [
        _make_raw_dict(
            category="arch_specs",
            subcategory="arch_specs.symbols",
            scope="core",
            status="verified",
            source_ref="spec/arch.md",
            summary="Arch spec symbols",
            raw_fingerprint_input="spec|spec/arch.md",
            data={"symbols": ["src/by_path.py", "pkg.by_module", "documented_fn"]},
        ),
        # 1. Matched via rel_path
        _make_raw_dict(
            category="interfaces",
            subcategory="interfaces.public_api",
            scope="core",
            status="verified",
            source_ref="src/by_path.py:1",
            summary="fn1",
            raw_fingerprint_input="api|src/by_path.py|fn1",
            data={"path": "src/by_path.py", "name": "fn1"},
        ),
        # 2. Matched via dotted module name from interfaces.modules
        _make_raw_dict(
            category="interfaces",
            subcategory="interfaces.modules",
            scope="core",
            status="verified",
            source_ref="src/by_mod.py",
            summary="module pkg.by_module",
            raw_fingerprint_input="mod|src/by_mod.py",
            data={"path": "src/by_mod.py", "module": "pkg.by_module"},
        ),
        _make_raw_dict(
            category="interfaces",
            subcategory="interfaces.public_api",
            scope="core",
            status="verified",
            source_ref="src/by_mod.py:1",
            summary="fn2",
            raw_fingerprint_input="api|src/by_mod.py|fn2",
            data={"path": "src/by_mod.py", "name": "fn2"},
        ),
        # 3. Matched via public symbol ("symbol" fallback key)
        _make_raw_dict(
            category="interfaces",
            subcategory="interfaces.public_api",
            scope="core",
            status="verified",
            source_ref="src/by_sym.py:1",
            summary="documented_fn",
            raw_fingerprint_input="api|src/by_sym.py|documented_fn",
            data={"path": "src/by_sym.py", "symbol": "documented_fn"},
        ),
        # 4. Unmatched -> MUST emit spec_x_interface gap
        _make_raw_dict(
            category="interfaces",
            subcategory="interfaces.public_api",
            scope="core",
            status="verified",
            source_ref="src/undoc.py:20",
            summary="zebra",
            raw_fingerprint_input="api|src/undoc.py|zebra",
            data={"path": "src/undoc.py", "name": "zebra"},
        ),
        _make_raw_dict(
            category="interfaces",
            subcategory="interfaces.public_api",
            scope="core",
            status="verified",
            source_ref="src/undoc.py:5",
            summary="alpha",
            raw_fingerprint_input="api|src/undoc.py|alpha",
            data={"path": "src/undoc.py", "symbol": "alpha"},
        ),
    ]

    catalog = reconcile_catalog(signals)
    gaps = catalog["subcategories"]["reconcile.core_gaps"]  # type: ignore[index]
    assert len(gaps) == 1

    gap = gaps[0]
    expected_fp = _expected_fp("reconcile.core_gaps|spec_x_interface|src/undoc.py")
    assert gap["fact_id"] == f"reconcile.core_gaps:{expected_fp}"
    assert gap["source_ref"] == "src/undoc.py"
    assert gap["join_keys"] == ["src/undoc.py", "alpha", "zebra"]
    assert gap["summary"] == (
        "Core public interface missing from architecture specs: src/undoc.py (symbols=2)"
    )
    assert gap["data"] == {
        "kind": "spec_x_interface",
        "path": "src/undoc.py",
        "public_symbols": ["alpha", "zebra"],
        "evidence_fact_ids": sorted(
            [
                f"interfaces.public_api:{_expected_fp('api|src/undoc.py|alpha')}",
                f"interfaces.public_api:{_expected_fp('api|src/undoc.py|zebra')}",
            ]
        ),
    }


def test_rule_c_spec_x_interface_symbols_list_extraction_and_matching() -> None:
    signals = [
        _make_raw_dict(
            category="arch_specs",
            subcategory="arch_specs.symbols",
            scope="core",
            status="verified",
            source_ref="spec/arch.md",
            summary="Arch spec symbols",
            raw_fingerprint_input="spec|spec/arch.md",
            data={"symbols": ["foo", "bar", "Baz"]},
        ),
        # Matched via "def foo(x)" -> "foo"
        _make_raw_dict(
            category="interfaces",
            subcategory="interfaces.public_api",
            scope="core",
            status="verified",
            source_ref="src/mod_def.py",
            summary="Public API list (def)",
            raw_fingerprint_input="api|src/mod_def.py",
            data={"path": "src/mod_def.py", "symbols": ["def foo(x: int) -> str"]},
        ),
        # Matched via "async def bar()" -> "bar"
        _make_raw_dict(
            category="interfaces",
            subcategory="interfaces.public_api",
            scope="core",
            status="verified",
            source_ref="src/mod_async.py",
            summary="Public API list (async def)",
            raw_fingerprint_input="api|src/mod_async.py",
            data={"path": "src/mod_async.py", "symbols": ("async def bar()",)},
        ),
        # Matched via "class Baz" -> "Baz"
        _make_raw_dict(
            category="interfaces",
            subcategory="interfaces.public_api",
            scope="core",
            status="verified",
            source_ref="src/mod_cls.py",
            summary="Public API list (class)",
            raw_fingerprint_input="api|src/mod_cls.py",
            data={"path": "src/mod_cls.py", "symbols": ["class Baz"]},
        ),
        # Unmatched file with def, async def, and class(Base) signatures
        _make_raw_dict(
            category="interfaces",
            subcategory="interfaces.public_api",
            scope="core",
            status="verified",
            source_ref="src/unmatched_sigs.py",
            summary="Public API list (unmatched)",
            raw_fingerprint_input="api|src/unmatched_sigs.py",
            data={
                "path": "src/unmatched_sigs.py",
                "symbols": [
                    "def zeta(a, b)",
                    "async def alpha()",
                    "class Beta(Base)",
                    "   ",
                ],
            },
        ),
    ]

    catalog = reconcile_catalog(signals)
    gaps = catalog["subcategories"]["reconcile.core_gaps"]  # type: ignore[index]
    assert len(gaps) == 1

    gap = gaps[0]
    expected_fp = _expected_fp("reconcile.core_gaps|spec_x_interface|src/unmatched_sigs.py")
    assert gap["fact_id"] == f"reconcile.core_gaps:{expected_fp}"
    assert gap["join_keys"] == ["src/unmatched_sigs.py", "Beta", "alpha", "zeta"]
    assert gap["summary"] == (
        "Core public interface missing from architecture specs: src/unmatched_sigs.py (symbols=3)"
    )
    assert gap["data"] == {
        "kind": "spec_x_interface",
        "path": "src/unmatched_sigs.py",
        "public_symbols": ["Beta", "alpha", "zeta"],
        "evidence_fact_ids": [f"interfaces.public_api:{_expected_fp('api|src/unmatched_sigs.py')}"],
    }


def test_rule_c_spec_x_interface_matches_by_basename() -> None:
    signals = [
        _make_raw_dict(
            category="arch_specs",
            subcategory="arch_specs.symbols",
            scope="core",
            status="verified",
            source_ref="spec/arch.md",
            summary="Spec references basename main.py",
            raw_fingerprint_input="spec|spec/arch.md|basename",
            data={"symbols": ["main.py"]},
        ),
        # Matched via basename ("src/pkg/main.py".rsplit("/", 1)[-1] == "main.py")
        _make_raw_dict(
            category="interfaces",
            subcategory="interfaces.public_api",
            scope="core",
            status="verified",
            source_ref="src/pkg/main.py",
            summary="CLI entrypoint",
            raw_fingerprint_input="api|src/pkg/main.py",
            data={"path": "src/pkg/main.py", "symbols": ["def entrypoint()"]},
        ),
        # Unmatched basename -> MUST emit gap
        _make_raw_dict(
            category="interfaces",
            subcategory="interfaces.public_api",
            scope="core",
            status="verified",
            source_ref="src/pkg/other.py",
            summary="Other module",
            raw_fingerprint_input="api|src/pkg/other.py",
            data={"path": "src/pkg/other.py", "symbols": ["def helper()"]},
        ),
    ]

    catalog = reconcile_catalog(signals)
    gaps = catalog["subcategories"]["reconcile.core_gaps"]  # type: ignore[index]
    assert len(gaps) == 1
    assert gaps[0]["source_ref"] == "src/pkg/other.py"
    assert gaps[0]["data"]["public_symbols"] == ["helper"]


def test_rule_c_spec_x_interface_combines_scalar_and_list_symbols() -> None:
    signals = [
        _make_raw_dict(
            category="arch_specs",
            subcategory="arch_specs.symbols",
            scope="core",
            status="verified",
            source_ref="spec/arch.md",
            summary="Spec symbols",
            raw_fingerprint_input="spec|spec/arch.md|combo",
            data={"symbols": ["unrelated"]},
        ),
        _make_raw_dict(
            category="interfaces",
            subcategory="interfaces.public_api",
            scope="core",
            status="verified",
            source_ref="src/combo.py",
            summary="Combo scalar + list",
            raw_fingerprint_input="api|src/combo.py",
            data={
                "path": "src/combo.py",
                "name": "scalar_fn",
                "symbols": ["def scalar_fn()", "async def list_fn(x)"],
            },
        ),
    ]

    catalog = reconcile_catalog(signals)
    gaps = catalog["subcategories"]["reconcile.core_gaps"]  # type: ignore[index]
    assert len(gaps) == 1
    assert gaps[0]["data"]["public_symbols"] == ["list_fn", "scalar_fn"]
    assert gaps[0]["join_keys"] == ["src/combo.py", "list_fn", "scalar_fn"]


# ---------------------------------------------------------------------------
# Core-only routing, summary counts, schema, and fail-closed top-level errors
# ---------------------------------------------------------------------------


def test_empty_catalog_schema_and_mandatory_routing_views() -> None:
    catalog = reconcile_catalog([], repo_name="empty-repo")

    assert catalog["schema_version"] == "1.0"
    assert catalog["repo_name"] == "empty-repo"
    assert catalog["facts_by_id"] == {}
    assert catalog["subcategories"] == {
        "reconcile.core_conflicts": [],
        "reconcile.core_gaps": [],
        "reconcile.core_stale": [],
        "reconcile.core_unknowns": [],
        "reconcile.non_core_flags": [],
    }
    assert catalog["summary"] == {
        "total_facts": 0,
        "by_scope": {"core": 0, "tests": 0, "examples": 0, "docs": 0},
        "by_status": {"verified": 0, "conflict": 0, "gap": 0, "stale": 0, "unknown": 0},
        "core_conflicts": 0,
        "core_gaps": 0,
        "core_cross_gaps": 0,
        "core_stale": 0,
        "core_unknowns": 0,
        "non_core_flags": 0,
    }
    json.dumps(catalog)


def test_core_vs_non_core_routing_summary_and_sorted_keys() -> None:
    signals = (
        # Core facts across all statuses + triggering Rule A
        _make_raw_dict(
            category="hotspots",
            subcategory="hotspots.complexity",
            scope="core",
            status="verified",
            source_ref="src/x.py:1",
            summary="hotspot",
            raw_fingerprint_input="hs|src/x.py",
            data={"cc": 10},
        ),
        _RawSignalObj(
            category="git",
            subcategory="git.churn",
            scope="core",
            status="verified",
            source_ref="src/x.py",
            summary="churn",
            join_keys=("src/x.py",),
            raw_fingerprint_input="churn|src/x.py",
            data={"commits": 12},
        ),
        _make_raw_dict(
            category="arch",
            subcategory="arch.conflict",
            scope="core",
            status="conflict",
            source_ref="src/x.py",
            summary="core conflict",
            raw_fingerprint_input="core|conflict",
        ),
        _make_raw_dict(
            category="arch",
            subcategory="arch.gap",
            scope="core",
            status="gap",
            source_ref="src/x.py",
            summary="upstream core gap",
            raw_fingerprint_input="core|gap",
        ),
        _make_raw_dict(
            category="arch",
            subcategory="arch.stale",
            scope="core",
            status="stale",
            source_ref="src/x.py",
            summary="core stale",
            raw_fingerprint_input="core|stale",
        ),
        _make_raw_dict(
            category="arch",
            subcategory="arch.unknown",
            scope="core",
            status="unknown",
            source_ref="src/x.py",
            summary="core unknown",
            raw_fingerprint_input="core|unknown",
        ),
        # Non-core facts: verified excluded from non_core_flags; conflict/gap/stale/unknown included
        _make_raw_dict(
            category="docs",
            subcategory="docs.check",
            scope="docs",
            status="verified",
            source_ref="README.md",
            summary="docs verified",
            raw_fingerprint_input="docs|verified",
        ),
        _make_raw_dict(
            category="docs",
            subcategory="docs.check",
            scope="docs",
            status="stale",
            source_ref="README.md",
            summary="docs stale",
            raw_fingerprint_input="docs|stale",
        ),
        _make_raw_dict(
            category="tests",
            subcategory="tests.check",
            scope="tests",
            status="conflict",
            source_ref="tests/t.py",
            summary="tests conflict",
            raw_fingerprint_input="tests|conflict",
        ),
        _make_raw_dict(
            category="examples",
            subcategory="examples.check",
            scope="examples",
            status="unknown",
            source_ref="examples/e.py",
            summary="examples unknown",
            raw_fingerprint_input="examples|unknown",
        ),
    )

    catalog = reconcile_catalog(signals, repo_name="sample")
    subcats = catalog["subcategories"]
    summary = catalog["summary"]
    facts_by_id = catalog["facts_by_id"]

    assert isinstance(subcats, dict)
    assert isinstance(summary, dict)
    assert isinstance(facts_by_id, dict)

    # Sorted keys
    assert list(facts_by_id.keys()) == sorted(facts_by_id.keys())
    assert list(subcats.keys()) == sorted(subcats.keys())

    # 10 upstream + 1 synthesized hotspot_x_churn = 11 total
    assert len(facts_by_id) == 11
    assert summary["total_facts"] == 11
    assert summary["by_scope"] == {"core": 7, "tests": 1, "examples": 1, "docs": 2}
    assert summary["by_status"] == {
        "verified": 3,
        "conflict": 2,
        "gap": 2,
        "stale": 2,
        "unknown": 2,
    }
    assert summary["core_conflicts"] == 1
    assert summary["core_gaps"] == 2  # 1 upstream + 1 synthesized
    assert summary["core_cross_gaps"] == 1
    assert summary["core_stale"] == 1
    assert summary["core_unknowns"] == 1
    assert summary["non_core_flags"] == 3  # docs stale, tests conflict, examples unknown

    assert len(subcats["reconcile.core_conflicts"]) == 1
    assert len(subcats["reconcile.core_gaps"]) == 1
    assert len(subcats["reconcile.core_stale"]) == 1
    assert len(subcats["reconcile.core_unknowns"]) == 1
    assert len(subcats["reconcile.non_core_flags"]) == 3
    assert all(f["scope"] != "core" for f in subcats["reconcile.non_core_flags"])
    assert all(f["status"] != "verified" for f in subcats["reconcile.non_core_flags"])

    # JSON serializable
    json.dumps(catalog)


@pytest.mark.parametrize("bad_signals", [None, "abc", 123, {"a": 1}, set()])
def test_reconcile_catalog_rejects_invalid_raw_signals_container(bad_signals: object) -> None:
    with pytest.raises(ValueError):
        reconcile_catalog(bad_signals)  # type: ignore[arg-type]


@pytest.mark.parametrize("bad_repo_name", [None, 123, ["repo"]])
def test_reconcile_catalog_rejects_non_str_repo_name(bad_repo_name: object) -> None:
    with pytest.raises(ValueError):
        reconcile_catalog([], repo_name=bad_repo_name)  # type: ignore[arg-type]


def test_reconcile_catalog_propagates_element_validation_error() -> None:
    valid = _make_raw_dict()
    invalid = _make_raw_dict(scope="invalid_scope")
    with pytest.raises(ValueError):
        reconcile_catalog([valid, invalid])
