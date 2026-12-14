from __future__ import annotations

import copy
import json
import pytest

from catalog_query_core import (
    ALLOWED_FORMATS,
    ALLOWED_SCOPES,
    ALLOWED_STATUSES,
    DEFAULT_LIMIT,
    find_importers,
    list_subcategories,
    query_facts,
    render_query_result,
)


def _make_fact(
    fact_id: str,
    *,
    scope: str = "core",
    status: str = "verified",
    source_ref: str = "src/app.py",
    summary: str = "Summary text",
    data: object = None,
) -> dict[str, object]:
    fact: dict[str, object] = {
        "fact_id": fact_id,
        "scope": scope,
        "status": status,
        "source_ref": source_ref,
        "summary": summary,
    }
    if data is not None:
        fact["data"] = data
    return fact


def _sample_catalog() -> dict[str, object]:
    f1 = _make_fact(
        "f-1",
        scope="core",
        status="verified",
        source_ref="src/api/routes.py",
        summary="Defines /health endpoint",
        data={"path": "src/api/routes.py"},
    )
    f2 = _make_fact(
        "f-2",
        scope="tests",
        status="conflict",
        source_ref="tests/test_routes.py",
        summary="Asserts 200 OK on /health",
        data={"path": "tests/test_routes.py"},
    )
    f3 = _make_fact(
        "f-3",
        scope="core",
        status="gap",
        source_ref="docs/spec.md",
        summary="Missing rate limit spec",
        data={"path": "src/api/rate_limit.py"},
    )
    f4 = _make_fact(
        "f-4",
        scope="docs",
        status="stale",
        source_ref="docs/readme.md",
        summary="Outdated CLI flags",
        data="non-dict-data",
    )
    f5 = _make_fact(
        "f-5",
        scope="examples",
        status="unknown",
        source_ref="examples/demo.py",
        summary="Demo script",
    )
    return {
        "subcategories": {
            "models": [f3],
            "apis": [f1, f2],
            "routing_all": [f1, f3, f4],
            "empty_cat": [],
            "examples_cat": [f5],
        }
    }


def _imports_catalog() -> dict[str, object]:
    imp1 = _make_fact(
        "imp-1",
        scope="core",
        status="verified",
        source_ref="aider/main.py",
        summary="Imports aider.exceptions directly",
        data={"path": "aider/main.py", "imports": ["os", "aider.exceptions", "aider.io"]},
    )
    imp2 = _make_fact(
        "imp-2",
        scope="core",
        status="verified",
        source_ref="aider/models.py",
        summary="Imports ExInfo from aider.exceptions",
        data={
            "path": "aider/models.py",
            "imports": ("aider.exceptions.ExInfo", "aider.coders.base_coder"),
        },
    )
    imp3 = _make_fact(
        "imp-3",
        scope="tests",
        status="verified",
        source_ref="tests/test_exceptions.py",
        summary="Tests aider.exceptions.ExInfo.sub",
        data={
            "path": "tests/test_exceptions.py",
            "imports": ["pytest", "aider.exceptions.ExInfo.sub"],
        },
    )
    imp4 = _make_fact(
        "imp-4",
        scope="core",
        status="verified",
        source_ref="aider/other.py",
        summary="Imports sibling prefix aider.exceptions_extra and aider.coders_v2",
        data={
            "path": "aider/other.py",
            "imports": ["aider.exceptions_extra", "aider.coders_v2"],
        },
    )
    imp5 = _make_fact(
        "imp-5",
        scope="core",
        status="verified",
        source_ref="aider/cli.py",
        summary="Imports package aider.coders",
        data={"path": "aider/cli.py", "imports": ["aider.coders"]},
    )
    return {
        "subcategories": {
            "interfaces.imports": [imp1, imp2, imp3, imp4, imp5],
            "apis": [
                _make_fact(
                    "api-1",
                    scope="core",
                    source_ref="aider/api.py",
                    summary="Non-import fact with imports key",
                    data={"imports": ["aider.exceptions"]},
                )
            ],
        }
    }


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------


def test_public_constants() -> None:
    assert ALLOWED_SCOPES == frozenset({"core", "tests", "examples", "docs"})
    assert isinstance(ALLOWED_SCOPES, frozenset)
    assert ALLOWED_STATUSES == ("verified", "conflict", "gap", "stale", "unknown")
    assert isinstance(ALLOWED_STATUSES, tuple)
    assert ALLOWED_FORMATS == frozenset({"compact", "json"})
    assert isinstance(ALLOWED_FORMATS, frozenset)
    assert DEFAULT_LIMIT == 50


# ---------------------------------------------------------------------------
# list_subcategories
# ---------------------------------------------------------------------------


def test_list_subcategories_full_sorted_with_fixed_five_status_keys() -> None:
    catalog = _sample_catalog()
    rows = list_subcategories(catalog)

    assert [r["subcategory"] for r in rows] == [
        "apis",
        "empty_cat",
        "examples_cat",
        "models",
        "routing_all",
    ]
    by_name = {r["subcategory"]: r for r in rows}

    assert by_name["apis"] == {
        "subcategory": "apis",
        "count": 2,
        "by_status": {
            "verified": 1,
            "conflict": 1,
            "gap": 0,
            "stale": 0,
            "unknown": 0,
        },
    }
    assert by_name["empty_cat"] == {
        "subcategory": "empty_cat",
        "count": 0,
        "by_status": {
            "verified": 0,
            "conflict": 0,
            "gap": 0,
            "stale": 0,
            "unknown": 0,
        },
    }
    for row in rows:
        assert tuple(row["by_status"].keys()) == ALLOWED_STATUSES
        assert sum(row["by_status"].values()) == row["count"]


def test_list_subcategories_scope_filter_retains_zeros_by_default() -> None:
    catalog = _sample_catalog()
    rows = list_subcategories(catalog, scope="core")

    assert [r["subcategory"] for r in rows] == [
        "apis",
        "empty_cat",
        "examples_cat",
        "models",
        "routing_all",
    ]
    counts = {r["subcategory"]: r["count"] for r in rows}
    assert counts == {
        "apis": 1,
        "empty_cat": 0,
        "examples_cat": 0,
        "models": 1,
        "routing_all": 2,
    }


def test_list_subcategories_non_empty_only_and_scope() -> None:
    catalog = _sample_catalog()
    rows = list_subcategories(catalog, non_empty_only=True)
    assert [r["subcategory"] for r in rows] == [
        "apis",
        "examples_cat",
        "models",
        "routing_all",
    ]

    scoped_rows = list_subcategories(catalog, scope="docs", non_empty_only=True)
    assert scoped_rows == [
        {
            "subcategory": "routing_all",
            "count": 1,
            "by_status": {
                "verified": 0,
                "conflict": 0,
                "gap": 0,
                "stale": 1,
                "unknown": 0,
            },
        }
    ]


def test_list_subcategories_unknown_or_missing_status_maps_to_unknown() -> None:
    catalog = {
        "subcategories": {
            "misc": [
                {"fact_id": "a", "scope": "core"},
                {"fact_id": "b", "scope": "core", "status": "custom_weird"},
                {"fact_id": "c", "scope": "core", "status": "verified"},
            ]
        }
    }
    rows = list_subcategories(catalog)
    assert rows == [
        {
            "subcategory": "misc",
            "count": 3,
            "by_status": {
                "verified": 1,
                "conflict": 0,
                "gap": 0,
                "stale": 0,
                "unknown": 2,
            },
        }
    ]


def test_list_subcategories_empty_catalog() -> None:
    assert list_subcategories({"subcategories": {}}) == []


# ---------------------------------------------------------------------------
# query_facts
# ---------------------------------------------------------------------------


def test_query_facts_single_and_multi_key_preserves_order_and_dedupes_keys() -> None:
    catalog = _sample_catalog()
    res = query_facts(catalog, ["models", "apis", "models"])

    assert res["keys"] == ["models", "apis"]
    assert res["scope"] is None
    assert res["path_prefix"] is None
    assert res["total_matched"] == 3
    assert res["returned"] == 3
    assert res["truncated"] is False
    assert [f["fact_id"] for f in res["facts"]] == ["f-3", "f-1", "f-2"]


def test_query_facts_accepts_tuple_keys() -> None:
    catalog = _sample_catalog()
    res = query_facts(catalog, ("examples_cat",))

    assert res["keys"] == ["examples_cat"]
    assert [f["fact_id"] for f in res["facts"]] == ["f-5"]


def test_query_facts_dedupes_fact_id_across_routing_views_and_subcategories() -> None:
    catalog = _sample_catalog()
    # routing_all has [f-1, f-3, f-4]; apis has [f-1, f-2]; models has [f-3]
    res = query_facts(catalog, ["routing_all", "apis", "models"])

    assert [f["fact_id"] for f in res["facts"]] == ["f-1", "f-3", "f-4", "f-2"]
    assert res["total_matched"] == 4
    assert res["returned"] == 4
    assert res["truncated"] is False


def test_query_facts_preserves_first_occurrence_on_duplicate_fact_id() -> None:
    first = _make_fact("dup-1", summary="from first view")
    second = _make_fact("dup-1", summary="from second view")
    catalog = {"subcategories": {"view_a": [first], "view_b": [second]}}

    res = query_facts(catalog, ["view_a", "view_b"])
    assert len(res["facts"]) == 1
    assert res["facts"][0]["summary"] == "from first view"


def test_query_facts_does_not_collapse_facts_without_fact_id() -> None:
    catalog = {
        "subcategories": {
            "misc": [
                {"scope": "core", "status": "verified", "source_ref": "a.py", "summary": "A"},
                {"scope": "core", "status": "verified", "source_ref": "b.py", "summary": "B"},
            ]
        }
    }
    res = query_facts(catalog, ["misc"])
    assert res["total_matched"] == 2
    assert res["returned"] == 2


def test_query_facts_scope_filter() -> None:
    catalog = _sample_catalog()
    res = query_facts(catalog, ["apis", "routing_all"], scope="tests")

    assert res["scope"] == "tests"
    assert [f["fact_id"] for f in res["facts"]] == ["f-2"]
    assert res["total_matched"] == 1
    assert res["returned"] == 1
    assert res["truncated"] is False


def test_query_facts_path_prefix_matches_source_ref_and_data_path() -> None:
    catalog = _sample_catalog()
    # f-1 matches via source_ref ("src/api/routes.py")
    # f-3 has source_ref="docs/spec.md" but data["path"]="src/api/rate_limit.py"
    # f-4 has non-dict data="non-dict-data" and must not crash
    res = query_facts(catalog, ["apis", "routing_all", "models"], path_prefix="src/api/")

    assert res["path_prefix"] == "src/api/"
    assert [f["fact_id"] for f in res["facts"]] == ["f-1", "f-3"]
    assert res["total_matched"] == 2
    assert res["returned"] == 2


def test_query_facts_path_prefix_and_scope_combined() -> None:
    catalog = _sample_catalog()
    res = query_facts(
        catalog,
        ["routing_all", "apis"],
        scope="docs",
        path_prefix="docs/",
    )
    assert [f["fact_id"] for f in res["facts"]] == ["f-4"]


def test_query_facts_limit_and_truncation_boundaries() -> None:
    catalog = _sample_catalog()
    # 4 unique facts across routing_all + apis
    truncated_res = query_facts(catalog, ["routing_all", "apis"], limit=2)
    assert truncated_res["total_matched"] == 4
    assert truncated_res["returned"] == 2
    assert truncated_res["truncated"] is True
    assert [f["fact_id"] for f in truncated_res["facts"]] == ["f-1", "f-3"]

    exact_res = query_facts(catalog, ["routing_all", "apis"], limit=4)
    assert exact_res["total_matched"] == 4
    assert exact_res["returned"] == 4
    assert exact_res["truncated"] is False


def test_query_facts_does_not_mutate_inputs() -> None:
    catalog = _sample_catalog()
    catalog_before = copy.deepcopy(catalog)
    keys = ["apis", "apis"]

    _ = query_facts(catalog, keys, scope="core", limit=1)
    assert catalog == catalog_before
    assert keys == ["apis", "apis"]


# ---------------------------------------------------------------------------
# find_importers (v1.1)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "raw_target",
    [
        "aider/exceptions.py",
        "./aider/exceptions.py",
        "/aider/exceptions.py",
        "  ./aider/exceptions.py  ",
        "aider/exceptions",
        "aider/exceptions/",
    ],
)
def test_find_importers_file_path_target_normalization_and_segment_boundary(
    raw_target: str,
) -> None:
    catalog = _imports_catalog()
    res = find_importers(catalog, raw_target)

    assert res["keys"] == ["interfaces.imports"]
    assert res["scope"] is None
    assert res["path_prefix"] == "aider.exceptions"
    assert res["total_matched"] == 3
    assert res["returned"] == 3
    assert res["truncated"] is False
    # imp-4 imports aider.exceptions_extra and must NOT match; api-1 is not in interfaces.imports
    assert [f["fact_id"] for f in res["facts"]] == ["imp-1", "imp-2", "imp-3"]


@pytest.mark.parametrize(
    "init_target",
    [
        "aider/coders/__init__.py",
        "./aider/coders/__init__.py",
        "/aider/coders/__init__.py",
    ],
)
def test_find_importers_init_py_target(init_target: str) -> None:
    catalog = _imports_catalog()
    res = find_importers(catalog, init_target)

    assert res["keys"] == ["interfaces.imports"]
    assert res["path_prefix"] == "aider.coders"
    assert res["total_matched"] == 2
    assert res["returned"] == 2
    assert res["truncated"] is False
    # Matches aider.coders.base_coder (imp-2) and aider.coders (imp-5), NOT aider.coders_v2 (imp-4)
    assert [f["fact_id"] for f in res["facts"]] == ["imp-2", "imp-5"]


def test_find_importers_dotted_target_and_submodule_match() -> None:
    catalog = _imports_catalog()

    dotted_res = find_importers(catalog, "aider.exceptions")
    assert dotted_res["path_prefix"] == "aider.exceptions"
    assert [f["fact_id"] for f in dotted_res["facts"]] == ["imp-1", "imp-2", "imp-3"]

    sub_res = find_importers(catalog, "aider.exceptions.ExInfo")
    assert sub_res["path_prefix"] == "aider.exceptions.ExInfo"
    # imp-1 only imports parent aider.exceptions and must NOT match submodule target
    assert [f["fact_id"] for f in sub_res["facts"]] == ["imp-2", "imp-3"]
    assert sub_res["total_matched"] == 2
    assert sub_res["returned"] == 2
    assert sub_res["truncated"] is False


def test_find_importers_scope_filter() -> None:
    catalog = _imports_catalog()

    core_res = find_importers(catalog, "aider/exceptions.py", scope="core")
    assert core_res["scope"] == "core"
    assert [f["fact_id"] for f in core_res["facts"]] == ["imp-1", "imp-2"]
    assert core_res["total_matched"] == 2

    tests_res = find_importers(catalog, "aider/exceptions.py", scope="tests")
    assert tests_res["scope"] == "tests"
    assert [f["fact_id"] for f in tests_res["facts"]] == ["imp-3"]
    assert tests_res["total_matched"] == 1

    docs_res = find_importers(catalog, "aider/exceptions.py", scope="docs")
    assert docs_res["scope"] == "docs"
    assert docs_res["facts"] == []
    assert docs_res["total_matched"] == 0
    assert docs_res["returned"] == 0
    assert docs_res["truncated"] is False


def test_find_importers_limit_and_truncation_boundaries() -> None:
    catalog = _imports_catalog()

    truncated_res = find_importers(catalog, "aider.exceptions", limit=2)
    assert truncated_res["total_matched"] == 3
    assert truncated_res["returned"] == 2
    assert truncated_res["truncated"] is True
    assert [f["fact_id"] for f in truncated_res["facts"]] == ["imp-1", "imp-2"]

    exact_res = find_importers(catalog, "aider.exceptions", limit=3)
    assert exact_res["total_matched"] == 3
    assert exact_res["returned"] == 3
    assert exact_res["truncated"] is False


def test_find_importers_missing_interfaces_imports_subcategory() -> None:
    catalog = _sample_catalog()
    res = find_importers(catalog, "aider/exceptions.py", scope="core")

    assert res == {
        "keys": ["interfaces.imports"],
        "scope": "core",
        "path_prefix": "aider.exceptions",
        "total_matched": 0,
        "returned": 0,
        "truncated": False,
        "facts": [],
    }


def test_find_importers_dedupes_fact_id_and_preserves_missing_fact_id() -> None:
    catalog = {
        "subcategories": {
            "interfaces.imports": [
                _make_fact(
                    "dup-imp",
                    summary="first occurrence",
                    data={"imports": ["aider.exceptions"]},
                ),
                _make_fact(
                    "dup-imp",
                    summary="duplicate occurrence",
                    data={"imports": ["aider.exceptions"]},
                ),
                {
                    "scope": "core",
                    "status": "verified",
                    "source_ref": "a.py",
                    "summary": "no id A",
                    "data": {"imports": ["aider.exceptions"]},
                },
                {
                    "scope": "core",
                    "status": "verified",
                    "source_ref": "b.py",
                    "summary": "no id B",
                    "data": {"imports": ["aider.exceptions"]},
                },
            ]
        }
    }
    res = find_importers(catalog, "aider.exceptions")
    assert res["total_matched"] == 3
    assert res["returned"] == 3
    assert [f["summary"] for f in res["facts"]] == [
        "first occurrence",
        "no id A",
        "no id B",
    ]


def test_find_importers_ignores_malformed_data_and_non_string_imports() -> None:
    catalog = {
        "subcategories": {
            "interfaces.imports": [
                _make_fact("bad-1", data="not-a-dict"),
                _make_fact("bad-2", data={}),
                _make_fact("bad-3", data={"imports": None}),
                _make_fact("bad-4", data={"imports": "aider.exceptions"}),
                _make_fact("bad-5", data={"imports": {"aider.exceptions": True}}),
                _make_fact("good-1", data={"imports": [123, None, "aider.exceptions"]}),
            ]
        }
    }
    res = find_importers(catalog, "aider.exceptions")
    assert [f["fact_id"] for f in res["facts"]] == ["good-1"]
    assert res["total_matched"] == 1


def test_find_importers_does_not_mutate_catalog() -> None:
    catalog = _imports_catalog()
    before = copy.deepcopy(catalog)

    _ = find_importers(catalog, "aider/exceptions.py", scope="core", limit=1)
    assert catalog == before


def test_find_importers_render_query_result_compact_and_json() -> None:
    catalog = _imports_catalog()
    res = find_importers(catalog, "aider/exceptions.py", scope="core", limit=1)

    compact = render_query_result(res, fmt="compact")
    expected_compact = "\n".join(
        [
            "Query: interfaces.imports | matched=2 returned=1 scope=core path=aider.exceptions",
            "- [imp-1] (core|verified) aider/main.py: Imports aider.exceptions directly",
            "... truncated (1 more; increase --limit or narrow --path)",
        ]
    )
    assert compact == expected_compact

    rendered_json = render_query_result(res, fmt="json")
    assert rendered_json == json.dumps(res, indent=2, sort_keys=True, ensure_ascii=False)
    assert json.loads(rendered_json)["path_prefix"] == "aider.exceptions"

    empty_res = find_importers(_sample_catalog(), "aider/exceptions.py")
    assert render_query_result(empty_res, fmt="compact") == "\n".join(
        [
            "Query: interfaces.imports | matched=0 returned=0 path=aider.exceptions",
            "(no matching facts)",
        ]
    )


# ---------------------------------------------------------------------------
# render_query_result
# ---------------------------------------------------------------------------


def test_render_query_result_compact_basic() -> None:
    catalog = _sample_catalog()
    res = query_facts(catalog, ["apis"])
    rendered = render_query_result(res)

    expected = "\n".join(
        [
            "Query: apis | matched=2 returned=2",
            "- [f-1] (core|verified) src/api/routes.py: Defines /health endpoint",
            "- [f-2] (tests|conflict) tests/test_routes.py: Asserts 200 OK on /health",
        ]
    )
    assert rendered == expected


def test_render_query_result_compact_with_scope_path_and_truncation() -> None:
    catalog = _sample_catalog()
    res = query_facts(
        catalog,
        ["apis", "models"],
        scope="core",
        path_prefix="src/api/",
        limit=1,
    )
    rendered = render_query_result(res, fmt="compact")

    expected = "\n".join(
        [
            "Query: apis, models | matched=2 returned=1 scope=core path=src/api/",
            "- [f-1] (core|verified) src/api/routes.py: Defines /health endpoint",
            "... truncated (1 more; increase --limit or narrow --path)",
        ]
    )
    assert rendered == expected


def test_render_query_result_compact_with_scope_only_and_path_only() -> None:
    catalog = _sample_catalog()
    scope_only = query_facts(catalog, ["apis"], scope="core")
    assert render_query_result(scope_only).splitlines()[0] == (
        "Query: apis | matched=1 returned=1 scope=core"
    )

    path_only = query_facts(catalog, ["apis"], path_prefix="tests/")
    assert render_query_result(path_only).splitlines()[0] == (
        "Query: apis | matched=1 returned=1 path=tests/"
    )


def test_render_query_result_compact_empty_result() -> None:
    catalog = _sample_catalog()
    res = query_facts(catalog, ["empty_cat"], scope="core")
    rendered = render_query_result(res, fmt="compact")

    assert rendered == "\n".join(
        [
            "Query: empty_cat | matched=0 returned=0 scope=core",
            "(no matching facts)",
        ]
    )


def test_render_query_result_json_deterministic_and_unicode() -> None:
    fact = _make_fact("f-zh", summary="保留繁體中文摘要")
    res_a = {
        "facts": [fact],
        "truncated": False,
        "returned": 1,
        "total_matched": 1,
        "path_prefix": None,
        "scope": "core",
        "keys": ["apis"],
    }
    res_b = {
        "keys": ["apis"],
        "scope": "core",
        "path_prefix": None,
        "total_matched": 1,
        "returned": 1,
        "truncated": False,
        "facts": [fact],
    }

    out_a = render_query_result(res_a, fmt="json")
    out_b = render_query_result(res_b, fmt="json")

    assert out_a == out_b
    assert out_a == json.dumps(res_a, indent=2, sort_keys=True, ensure_ascii=False)
    assert "保留繁體中文摘要" in out_a


# ---------------------------------------------------------------------------
# Fail-Closed ValueError Tests
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad_catalog",
    [
        None,
        [],
        "not-a-dict",
        {},
        {"subcategories": None},
        {"subcategories": []},
        {"subcategories": {"": []}},
        {"subcategories": {"   ": []}},
        {"subcategories": {123: []}},  # type: ignore[dict-item]
        {"subcategories": {"apis": "not-a-list"}},
        {"subcategories": {"apis": ["not-a-dict"]}},
    ],
)
def test_invalid_catalog_raises_value_error(bad_catalog: object) -> None:
    with pytest.raises(ValueError):
        list_subcategories(bad_catalog)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        query_facts(bad_catalog, ["apis"])  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        find_importers(bad_catalog, "aider.exceptions")  # type: ignore[arg-type]


@pytest.mark.parametrize("bad_scope", ["", "invalid", "CORE", 123, ["core"]])
def test_invalid_scope_raises_value_error(bad_scope: object) -> None:
    catalog = _sample_catalog()
    with pytest.raises(ValueError):
        list_subcategories(catalog, scope=bad_scope)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        query_facts(catalog, ["apis"], scope=bad_scope)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        find_importers(catalog, "aider.exceptions", scope=bad_scope)  # type: ignore[arg-type]


@pytest.mark.parametrize("bad_flag", [1, 0, "true", None, []])
def test_list_subcategories_invalid_non_empty_only_raises_value_error(
    bad_flag: object,
) -> None:
    with pytest.raises(ValueError):
        list_subcategories(_sample_catalog(), non_empty_only=bad_flag)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "bad_keys",
    [
        [],
        (),
        "apis",
        {"apis"},
        None,
        [""],
        ["   "],
        [123],
        ["apis", ""],
        ["apis", "nonexistent_key"],
        ["unknown_only"],
    ],
)
def test_query_facts_invalid_or_unknown_keys_raises_value_error(
    bad_keys: object,
) -> None:
    with pytest.raises(ValueError):
        query_facts(_sample_catalog(), bad_keys)  # type: ignore[arg-type]


@pytest.mark.parametrize("bad_prefix", ["", "   ", "\t\n", 42, ["src/"]])
def test_query_facts_invalid_path_prefix_raises_value_error(bad_prefix: object) -> None:
    with pytest.raises(ValueError):
        query_facts(_sample_catalog(), ["apis"], path_prefix=bad_prefix)  # type: ignore[arg-type]


@pytest.mark.parametrize("bad_limit", [0, -1, -100, True, False, 1.5, "10", None])
def test_query_facts_invalid_limit_including_bool_raises_value_error(
    bad_limit: object,
) -> None:
    with pytest.raises(ValueError):
        query_facts(_sample_catalog(), ["apis"], limit=bad_limit)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "bad_target",
    [
        None,
        123,
        ["aider.exceptions"],
        "",
        "   ",
        "\t\n",
        "./",
        "/",
        "///",
        ".py",
        "./.py",
        "__init__.py",
        "/__init__.py",
        "./__init__.py",
    ],
)
def test_find_importers_invalid_target_raises_value_error(bad_target: object) -> None:
    with pytest.raises(ValueError):
        find_importers(_imports_catalog(), bad_target)  # type: ignore[arg-type]


@pytest.mark.parametrize("bad_limit", [0, -1, -100, True, False, 1.5, "10", None])
def test_find_importers_invalid_limit_including_bool_raises_value_error(
    bad_limit: object,
) -> None:
    with pytest.raises(ValueError):
        find_importers(_imports_catalog(), "aider.exceptions", limit=bad_limit)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "bad_result",
    [
        None,
        [],
        "not-a-dict",
        {},
        {"keys": ["apis"], "total_matched": 0, "returned": 0, "truncated": False},
        {"total_matched": 0, "returned": 0, "truncated": False, "facts": []},
        {"keys": ["apis"], "returned": 0, "truncated": False, "facts": []},
        {"keys": ["apis"], "total_matched": 0, "truncated": False, "facts": []},
        {"keys": ["apis"], "total_matched": 0, "returned": 0, "facts": []},
        {
            "keys": ["apis"],
            "total_matched": 0,
            "returned": 0,
            "truncated": False,
            "facts": "not-a-list",
        },
        {
            "keys": "apis",
            "total_matched": 0,
            "returned": 0,
            "truncated": False,
            "facts": [],
        },
    ],
)
def test_render_query_result_invalid_result_raises_value_error(
    bad_result: object,
) -> None:
    with pytest.raises(ValueError):
        render_query_result(bad_result)  # type: ignore[arg-type]


@pytest.mark.parametrize("bad_fmt", ["", "yaml", "JSON", "Compact", None, 123])
def test_render_query_result_invalid_format_raises_value_error(
    bad_fmt: object,
) -> None:
    valid_result = query_facts(_sample_catalog(), ["apis"])
    with pytest.raises(ValueError):
        render_query_result(valid_result, fmt=bad_fmt)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# v2.1 Cross-File Resolution & parent_candidates Tests
# ---------------------------------------------------------------------------


def _v21_catalog() -> dict[str, object]:
    """Catalog exercising v2.1 cross-file resolution, src/ layout, and candidate rules."""
    return {
        "subcategories": {
            "interfaces.modules": [
                _make_fact(
                    "mod-backend",
                    scope="core",
                    source_ref="zhiyi/sandbox/backend.py",
                    summary="Sandbox backend module",
                ),
                _make_fact(
                    "mod-src-lib-m",
                    scope="core",
                    source_ref="./src/lib/m.py",
                    summary="src-layout module lib.m",
                ),
                _make_fact(
                    "mod-src-init",
                    scope="core",
                    source_ref="src/__init__.py",
                    summary="Root src package init",
                ),
                _make_fact(
                    "mod-root-init",
                    scope="core",
                    source_ref="__init__.py",
                    summary="Root __init__.py should be skipped",
                ),
                _make_fact(
                    "mod-bad-empty-seg",
                    scope="core",
                    source_ref="broken//empty.py",
                    summary="Empty path segment should be skipped",
                ),
                _make_fact(
                    "mod-non-py",
                    scope="core",
                    source_ref="docs/readme.md",
                    summary="Non-python file ignored",
                ),
            ],
            "interfaces.imports": [
                # Confirmed Rule 2: from zhiyi.sandbox import backend (verified in known_modules)
                _make_fact(
                    "v21-from-submod",
                    scope="core",
                    source_ref="zhiyi/runner.py",
                    summary="from zhiyi.sandbox import backend",
                    data={
                        "imports": ["zhiyi.sandbox"],
                        "direct_imports": [],
                        "from_imports": {"zhiyi.sandbox": ["backend"]},
                    },
                ),
                # Zero noise: pure symbol import from zhiyi.sandbox
                _make_fact(
                    "v21-pure-symbol",
                    scope="core",
                    source_ref="zhiyi/errors.py",
                    summary="from zhiyi.sandbox import SandboxError",
                    data={
                        "imports": ["zhiyi.sandbox"],
                        "direct_imports": [],
                        "from_imports": {"zhiyi.sandbox": ["SandboxError"]},
                    },
                ),
                # Candidate Rule 2 (direct ancestor import): import zhiyi.sandbox
                _make_fact(
                    "v21-direct-parent",
                    scope="core",
                    source_ref="zhiyi/app.py",
                    summary="import zhiyi.sandbox",
                    data={
                        "imports": ["zhiyi.sandbox"],
                        "direct_imports": ["zhiyi.sandbox"],
                        "from_imports": {},
                    },
                ),
                # Candidate Rule 2 (nested from grand import pkg): from zhiyi import sandbox
                _make_fact(
                    "v21-from-grand",
                    scope="tests",
                    source_ref="tests/test_sandbox.py",
                    summary="from zhiyi import sandbox",
                    data={
                        "imports": ["zhiyi"],
                        "direct_imports": [],
                        "from_imports": {"zhiyi": ["sandbox"]},
                    },
                ),
                # Candidate Rule 3 (wildcard ancestor import): from zhiyi.sandbox import *
                _make_fact(
                    "v21-wildcard",
                    scope="core",
                    source_ref="zhiyi/compat.py",
                    summary="from zhiyi.sandbox import *",
                    data={
                        "imports": ["zhiyi.sandbox"],
                        "direct_imports": [],
                        "from_imports": {"zhiyi.sandbox": ["*"]},
                    },
                ),
                # Candidate Rule 4 (legacy v2.0 catalog, no from_imports): imports zhiyi.sandbox
                _make_fact(
                    "v21-legacy",
                    scope="core",
                    source_ref="zhiyi/legacy.py",
                    summary="Legacy v2.0 fact importing zhiyi.sandbox",
                    data={
                        "imports": ["zhiyi.sandbox"],
                    },
                ),
                # src/ layout confirmed hit: from lib import m
                _make_fact(
                    "v21-src-consumer",
                    scope="core",
                    source_ref="src/app/main.py",
                    summary="from lib import m",
                    data={
                        "imports": ["lib"],
                        "direct_imports": [],
                        "from_imports": {"lib": ["m"]},
                    },
                ),
                # Candidate Rule 1 (unverified exact-name from import for .so / external / ignored)
                _make_fact(
                    "v21-unverified-so",
                    scope="core",
                    source_ref="zhiyi/native.py",
                    summary="from pkg import helper (.so not in catalog)",
                    data={
                        "imports": ["pkg"],
                        "direct_imports": [],
                        "from_imports": {"pkg": ["helper"]},
                    },
                ),
                # Candidate Rule 2 on external/ignored subpackage (anc NOT in known_modules)
                _make_fact(
                    "v21-ext-grand",
                    scope="core",
                    source_ref="zhiyi/ext_client.py",
                    summary="from ext import pkg",
                    data={
                        "imports": ["ext"],
                        "direct_imports": [],
                        "from_imports": {"ext": ["pkg"]},
                    },
                ),
                # Single-segment target consumer
                _make_fact(
                    "v21-os",
                    scope="core",
                    source_ref="zhiyi/util.py",
                    summary="import os",
                    data={
                        "imports": ["os"],
                        "direct_imports": ["os"],
                        "from_imports": {},
                    },
                ),
            ],
        }
    }


def test_v21_confirmed_from_submodule_and_zero_noise_for_pure_symbol() -> None:
    catalog = _v21_catalog()
    res = find_importers(catalog, "zhiyi.sandbox.backend")

    # Confirmed hit via Rule 2 (from zhiyi.sandbox import backend, verified in known_modules)
    assert [f["fact_id"] for f in res["facts"]] == ["v21-from-submod"]
    assert res["total_matched"] == 1
    assert res["returned"] == 1
    assert res["truncated"] is False

    # Candidates: direct parent, from grand import pkg, wildcard, legacy;
    # pure symbol import (v21-pure-symbol) MUST NOT appear in either list!
    candidate_ids = [f["fact_id"] for f in res["parent_candidates"]]
    assert candidate_ids == [
        "v21-direct-parent",
        "v21-from-grand",
        "v21-wildcard",
        "v21-legacy",
    ]
    assert "v21-pure-symbol" not in candidate_ids
    assert "v21-from-submod" not in candidate_ids
    assert res["parent_candidates_total"] == 4
    assert res["parent_candidates_returned"] == 4
    assert res["parent_candidates_truncated"] is False


def test_v21_pure_symbol_import_only_produces_zero_noise_and_seven_key_dict() -> None:
    catalog = {
        "subcategories": {
            "interfaces.modules": [
                _make_fact("m-1", source_ref="zhiyi/sandbox/backend.py"),
            ],
            "interfaces.imports": [
                _make_fact(
                    "sym-only",
                    source_ref="zhiyi/errors.py",
                    data={
                        "imports": ["zhiyi.sandbox"],
                        "direct_imports": [],
                        "from_imports": {"zhiyi.sandbox": ["SandboxError"]},
                    },
                ),
            ],
        }
    }
    res = find_importers(catalog, "zhiyi.sandbox.backend")
    assert res == {
        "keys": ["interfaces.imports"],
        "scope": None,
        "path_prefix": "zhiyi.sandbox.backend",
        "total_matched": 0,
        "returned": 0,
        "truncated": False,
        "facts": [],
    }
    assert "parent_candidates" not in res


def test_v21_src_layout_confirmed_hit_and_src_init_not_stripped_to_empty() -> None:
    catalog = _v21_catalog()

    # Querying importable module "lib.m" confirms `from lib import m` via src/lib/m.py
    res = find_importers(catalog, "lib.m")
    assert [f["fact_id"] for f in res["facts"]] == ["v21-src-consumer"]
    assert res["total_matched"] == 1
    assert "parent_candidates" not in res

    # Querying "src/lib/m.py" normalizes to "src.lib.m" (does not strip src. from target)
    src_path_res = find_importers(catalog, "src/lib/m.py")
    assert src_path_res["path_prefix"] == "src.lib.m"
    assert src_path_res["total_matched"] == 0
    assert "parent_candidates" not in src_path_res


def test_v21_known_modules_derived_from_interfaces_imports_source_ref_too() -> None:
    # Even when interfaces.modules is absent, .py source_ref in interfaces.imports populates known_modules
    catalog = {
        "subcategories": {
            "interfaces.imports": [
                _make_fact(
                    "self-mod",
                    source_ref="pkg/sub.py",
                    data={"imports": [], "direct_imports": [], "from_imports": {}},
                ),
                _make_fact(
                    "caller",
                    source_ref="pkg/caller.py",
                    data={
                        "imports": ["pkg"],
                        "direct_imports": [],
                        "from_imports": {"pkg": ["sub"]},
                    },
                ),
            ],
        }
    }
    res = find_importers(catalog, "pkg.sub")
    assert [f["fact_id"] for f in res["facts"]] == ["caller"]
    assert res["total_matched"] == 1
    assert "parent_candidates" not in res


def test_v21_unverified_exact_from_import_is_fail_closed_parent_candidate() -> None:
    # Candidate Rule 1: pkg/helper.so is NOT in catalog -> unconfirmed candidate, NOT dropped
    catalog = _v21_catalog()
    res = find_importers(catalog, "pkg.helper")

    assert res["facts"] == []
    assert res["total_matched"] == 0
    assert res["returned"] == 0
    assert res["truncated"] is False
    assert [f["fact_id"] for f in res["parent_candidates"]] == ["v21-unverified-so"]
    assert res["parent_candidates_total"] == 1
    assert res["parent_candidates_returned"] == 1
    assert res["parent_candidates_truncated"] is False


def test_v21_external_from_grand_import_pkg_is_parent_candidate_without_known_modules() -> None:
    # Candidate Rule 2: `from ext import pkg` when querying `ext.pkg.sub` (ext.pkg NOT in known_modules)
    catalog = _v21_catalog()
    res = find_importers(catalog, "ext.pkg.sub")

    assert res["facts"] == []
    assert res["total_matched"] == 0
    assert [f["fact_id"] for f in res["parent_candidates"]] == ["v21-ext-grand"]
    assert res["parent_candidates_total"] == 1
    assert res["parent_candidates_returned"] == 1
    assert res["parent_candidates_truncated"] is False


def test_v21_legacy_catalog_explicit_none_from_imports_fallback() -> None:
    catalog = {
        "subcategories": {
            "interfaces.imports": [
                _make_fact(
                    "legacy-none",
                    source_ref="a.py",
                    data={"imports": ["pkg.sub"], "from_imports": None},
                ),
                _make_fact(
                    "legacy-sibling",
                    source_ref="b.py",
                    data={"imports": ["pkg.sub.other"]},
                ),
            ]
        }
    }
    res = find_importers(catalog, "pkg.sub.target")
    assert res["total_matched"] == 0
    assert [f["fact_id"] for f in res["parent_candidates"]] == ["legacy-none"]


def test_v21_single_segment_target_never_emits_parent_candidates_keys() -> None:
    catalog = _v21_catalog()
    res = find_importers(catalog, "os")

    assert [f["fact_id"] for f in res["facts"]] == ["v21-os"]
    assert res["total_matched"] == 1
    assert set(res.keys()) == {
        "keys",
        "scope",
        "path_prefix",
        "total_matched",
        "returned",
        "truncated",
        "facts",
    }


def test_v21_confirmed_excluded_before_limit_slicing_and_independent_candidate_limit() -> None:
    catalog = {
        "subcategories": {
            "interfaces.modules": [
                _make_fact("m-1", source_ref="zhiyi/sandbox/backend.py"),
            ],
            "interfaces.imports": [
                # Confirmed #1 (also has direct_imports of ancestor -> would match Candidate Rule 2 if not excluded)
                _make_fact(
                    "conf-1",
                    scope="core",
                    source_ref="a.py",
                    data={
                        "imports": ["zhiyi.sandbox.backend", "zhiyi.sandbox"],
                        "direct_imports": ["zhiyi.sandbox"],
                        "from_imports": {},
                    },
                ),
                # Confirmed #2 (truncated out when limit=1, but MUST still be excluded from parent_candidates!)
                _make_fact(
                    "conf-2",
                    scope="core",
                    source_ref="b.py",
                    data={
                        "imports": ["zhiyi.sandbox"],
                        "direct_imports": ["zhiyi.sandbox"],
                        "from_imports": {"zhiyi.sandbox": ["backend"]},
                    },
                ),
                # Candidate #1
                _make_fact(
                    "cand-1",
                    scope="core",
                    source_ref="c.py",
                    data={
                        "imports": ["zhiyi.sandbox"],
                        "direct_imports": ["zhiyi.sandbox"],
                        "from_imports": {},
                    },
                ),
                # Candidate #2 (duplicate fact_id of cand-1 -> deduped)
                _make_fact(
                    "cand-1",
                    scope="core",
                    source_ref="c_dup.py",
                    data={
                        "imports": ["zhiyi.sandbox"],
                        "direct_imports": ["zhiyi.sandbox"],
                        "from_imports": {},
                    },
                ),
                # Candidate #3
                _make_fact(
                    "cand-2",
                    scope="core",
                    source_ref="d.py",
                    data={
                        "imports": ["zhiyi.sandbox"],
                        "direct_imports": [],
                        "from_imports": {"zhiyi.sandbox": ["*"]},
                    },
                ),
                # Candidate #4 (different scope -> filtered out when scope="core")
                _make_fact(
                    "cand-tests",
                    scope="tests",
                    source_ref="tests/test_d.py",
                    data={
                        "imports": ["zhiyi.sandbox"],
                        "direct_imports": ["zhiyi.sandbox"],
                        "from_imports": {},
                    },
                ),
            ],
        }
    }

    res = find_importers(catalog, "zhiyi.sandbox.backend", scope="core", limit=1)
    assert res["total_matched"] == 2
    assert res["returned"] == 1
    assert res["truncated"] is True
    assert [f["fact_id"] for f in res["facts"]] == ["conf-1"]

    # conf-2 is NOT in parent_candidates even though it was truncated by limit=1;
    # cand-1 duplicate is deduped; cand-tests is filtered out by scope="core".
    assert res["parent_candidates_total"] == 2
    assert res["parent_candidates_returned"] == 1
    assert res["parent_candidates_truncated"] is True
    assert [f["fact_id"] for f in res["parent_candidates"]] == ["cand-1"]


def test_v21_scope_filtering_applies_to_both_confirmed_and_candidates() -> None:
    catalog = _v21_catalog()
    tests_res = find_importers(catalog, "zhiyi.sandbox.backend", scope="tests")

    assert tests_res["scope"] == "tests"
    assert tests_res["facts"] == []
    assert tests_res["total_matched"] == 0
    assert [f["fact_id"] for f in tests_res["parent_candidates"]] == ["v21-from-grand"]
    assert tests_res["parent_candidates_total"] == 1
    assert tests_res["parent_candidates_returned"] == 1
    assert tests_res["parent_candidates_truncated"] is False


def test_v21_render_query_result_compact_and_json_with_parent_candidates() -> None:
    catalog = _v21_catalog()
    res = find_importers(catalog, "zhiyi.sandbox.backend", scope="core", limit=2)

    compact = render_query_result(res, fmt="compact")
    expected_compact = "\n".join(
        [
            "Query: interfaces.imports | matched=1 returned=1 scope=core path=zhiyi.sandbox.backend",
            "- [v21-from-submod] (core|verified) zhiyi/runner.py: from zhiyi.sandbox import backend",
            "Parent-package candidates (unconfirmed): matched=3 returned=2",
            "- [v21-direct-parent] (core|verified) zhiyi/app.py: import zhiyi.sandbox",
            "- [v21-wildcard] (core|verified) zhiyi/compat.py: from zhiyi.sandbox import *",
            "... parent_candidates truncated (1 more; increase --limit)",
        ]
    )
    assert compact == expected_compact

    rendered_json = render_query_result(res, fmt="json")
    assert rendered_json == json.dumps(res, indent=2, sort_keys=True, ensure_ascii=False)
    parsed = json.loads(rendered_json)
    assert parsed["parent_candidates_total"] == 3
    assert parsed["parent_candidates_returned"] == 2
    assert parsed["parent_candidates_truncated"] is True
    assert [f["fact_id"] for f in parsed["parent_candidates"]] == [
        "v21-direct-parent",
        "v21-wildcard",
    ]


def test_v21_render_query_result_compact_empty_parent_candidates_identical_to_v20() -> None:
    res_without = {
        "keys": ["interfaces.imports"],
        "scope": None,
        "path_prefix": "pkg.mod",
        "total_matched": 0,
        "returned": 0,
        "truncated": False,
        "facts": [],
    }
    res_empty = {
        **res_without,
        "parent_candidates": [],
        "parent_candidates_total": 0,
        "parent_candidates_returned": 0,
        "parent_candidates_truncated": False,
    }
    assert render_query_result(res_empty, fmt="compact") == render_query_result(
        res_without, fmt="compact"
    )


def test_v21_render_query_result_omitted_parent_candidates_metadata_defaults_safely() -> None:
    cand = _make_fact(
        "c-1",
        scope="core",
        status="verified",
        source_ref="a.py",
        summary="import pkg",
    )
    res = {
        "keys": ["interfaces.imports"],
        "scope": None,
        "path_prefix": "pkg.sub",
        "total_matched": 0,
        "returned": 0,
        "truncated": False,
        "facts": [],
        "parent_candidates": [cand],
    }
    rendered = render_query_result(res, fmt="compact")
    expected = "\n".join(
        [
            "Query: interfaces.imports | matched=0 returned=0 path=pkg.sub",
            "(no matching facts)",
            "Parent-package candidates (unconfirmed): matched=1 returned=1",
            "- [c-1] (core|verified) a.py: import pkg",
        ]
    )
    assert rendered == expected


@pytest.mark.parametrize(
    "bad_extra",
    [
        {"parent_candidates": None},
        {"parent_candidates": "not-a-list"},
        {"parent_candidates": {}},
        {"parent_candidates": ()},
        {"parent_candidates": [], "parent_candidates_total": -1},
        {"parent_candidates": [], "parent_candidates_total": True},
        {"parent_candidates": [], "parent_candidates_total": "1"},
        {"parent_candidates": [], "parent_candidates_returned": -1},
        {"parent_candidates": [], "parent_candidates_returned": False},
        {"parent_candidates": [], "parent_candidates_returned": 1.5},
        {"parent_candidates": [], "parent_candidates_truncated": 1},
        {"parent_candidates": [], "parent_candidates_truncated": "false"},
        {"parent_candidates": [], "parent_candidates_truncated": None},
    ],
)
def test_v21_render_query_result_invalid_parent_candidates_raises_value_error(
    bad_extra: dict[str, object],
) -> None:
    base: dict[str, object] = {
        "keys": ["interfaces.imports"],
        "total_matched": 0,
        "returned": 0,
        "truncated": False,
        "facts": [],
    }
    base.update(bad_extra)
    with pytest.raises(ValueError):
        render_query_result(base, fmt="compact")
    with pytest.raises(ValueError):
        render_query_result(base, fmt="json")


def test_v22_severity_sorting_before_limit() -> None:
    cat: dict[str, object] = {
        "subcategories": {
            "hotspots.complexity": [
                {"fact_id": "hotspots.complexity:000000000001", "scope": "core", "source_ref": "a.py", "summary": "low", "data": {"cc": 11}},
                {"fact_id": "hotspots.complexity:000000000002", "scope": "core", "source_ref": "b.py", "summary": "high", "data": {"cc": 40}},
                {"fact_id": "hotspots.complexity:000000000003", "scope": "core", "source_ref": "c.py", "summary": "mid", "data": {"cc": 20}},
            ],
            "git.churn": [
                {"fact_id": "git.churn:000000000001", "scope": "core", "source_ref": "a.py", "summary": "low", "data": {"commits": 2}},
                {"fact_id": "git.churn:000000000002", "scope": "core", "source_ref": "b.py", "summary": "high", "data": {"commits": 9}},
            ],
            "git.cochange": [
                {"fact_id": "git.cochange:000000000001", "scope": "core", "source_ref": "a<->b", "summary": "low", "data": {"jaccard": 0.25}},
                {"fact_id": "git.cochange:000000000002", "scope": "core", "source_ref": "c<->d", "summary": "high", "data": {"jaccard": 0.75}},
            ],
        }
    }
    res_cc = query_facts(cat, ["hotspots.complexity"], limit=1, sort_by="severity")
    assert res_cc["facts"][0]["fact_id"] == "hotspots.complexity:000000000002"
    res_id = query_facts(cat, ["hotspots.complexity"], limit=1, sort_by="id")
    assert res_id["facts"][0]["fact_id"] == "hotspots.complexity:000000000001"
    res_ch = query_facts(cat, ["git.churn"], limit=1)
    assert res_ch["facts"][0]["fact_id"] == "git.churn:000000000002"
    res_co = query_facts(cat, ["git.cochange"], limit=1)
    assert res_co["facts"][0]["fact_id"] == "git.cochange:000000000002"


def test_v22_invalid_sort_by_and_unknown_key_close_match() -> None:
    cat: dict[str, object] = {"subcategories": {"hotspots.complexity": [], "git.churn": []}}
    with pytest.raises(ValueError, match="sort_by"):
        query_facts(cat, ["git.churn"], sort_by="auto")
    with pytest.raises(ValueError, match="zhiyimap list") as exc:
        query_facts(cat, ["hotspots.complexty"])
    assert "hotspots.complexity" in str(exc.value)
