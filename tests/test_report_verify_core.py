from __future__ import annotations

from dataclasses import FrozenInstanceError
import json
import re

import pytest

from report_verify_core import (
    FACT_ID_PATTERN,
    VerificationResult,
    extract_fact_ids_from_report,
    extract_fact_ids_from_text,
    verify_report,
)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------


def test_fact_id_pattern_constant_matches_spec() -> None:
    expected = (
        r"(?<![A-Za-z0-9_.:#-])[a-z_]+\.[a-z_]+:[0-9a-f]{12}"
        r"(?:#[1-9][0-9]*)?(?![A-Za-z0-9_.:#-])"
    )
    assert FACT_ID_PATTERN == expected
    assert re.compile(FACT_ID_PATTERN) is not None


# ---------------------------------------------------------------------------
# extract_fact_ids_from_text
# ---------------------------------------------------------------------------


def test_extract_from_text_markdown_delimiters_and_sorting() -> None:
    md = """
    # Blind-Spot Report
    - Primary conflict: `db.pool_size:abcdef012345`
    - Secondary: **api.timeout:0123456789ab** and [api.timeout:0123456789ab]
    - Collision suffix: (reconcile.core_conflicts:001122334455#2), "reconcile.core_conflicts:001122334455#10";
    - Bare token: env.var:fedcba987654
    """
    result = extract_fact_ids_from_text(md)
    assert result == (
        "api.timeout:0123456789ab",
        "db.pool_size:abcdef012345",
        "env.var:fedcba987654",
        "reconcile.core_conflicts:001122334455#10",
        "reconcile.core_conflicts:001122334455#2",
    )


def test_extract_from_text_empty_and_no_matches() -> None:
    assert extract_fact_ids_from_text("") == ()
    assert extract_fact_ids_from_text("No fact identifiers appear in this text.") == ()


@pytest.mark.parametrize(
    "bad_token",
    [
        "Aenv.var:0123456789ab",        # uppercase leading boundary
        "1env.var:0123456789ab",        # digit leading boundary
        "foo.env.var:0123456789ab",     # dot leading boundary
        "foo-env.var:0123456789ab",     # hyphen leading boundary
        "foo:env.var:0123456789ab",     # colon leading boundary
        "#env.var:0123456789ab",        # hash leading boundary
        "env.var:0123456789abc",        # 13 hex chars
        "env.var:0123456789a",          # 11 hex chars
        "env.var:0123456789AB",         # uppercase hex
        "Env.var:0123456789ab",         # uppercase domain
        "env.var:0123456789ab#0",       # collision suffix #0 invalid
        "env.var:0123456789ab#01",      # leading zero in suffix
        "env.var:0123456789ab#abc",     # non-numeric suffix
        "env.var:0123456789ab-tail",    # hyphen trailing boundary
        "env.var:0123456789ab.tail",    # dot trailing boundary
        "env.var:0123456789ab:tail",    # colon trailing boundary
        "env.var:0123456789ab_extra",   # underscore trailing boundary
        "envvar:0123456789ab",          # missing dot
        "env.var_0123456789ab",         # missing colon
        "fake:123",                     # short non-canonical
    ],
)
def test_extract_from_text_rejects_embedded_and_malformed_ids(bad_token: str) -> None:
    assert extract_fact_ids_from_text(f"Check {bad_token} here") == ()


@pytest.mark.parametrize("invalid_input", [None, 123, ["env.var:0123456789ab"], {"text": "a"}])
def test_extract_from_text_fail_closed_non_str(invalid_input: object) -> None:
    with pytest.raises(ValueError):
        extract_fact_ids_from_text(invalid_input)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# extract_fact_ids_from_report
# ---------------------------------------------------------------------------


def test_extract_from_report_str_passthrough() -> None:
    assert extract_fact_ids_from_report("See `env.var:0123456789ab#3`") == (
        "env.var:0123456789ab#3",
    )


def test_extract_from_report_dict_explicit_and_nested_prose() -> None:
    report: dict[str, object] = {
        "cited_fact_ids": ["  fake:123  ", "env.var:0123456789ab"],
        "summary": "Found issue in `api.auth:abcdef012345#2`",
        "sections": [
            {
                "title": "Database",
                "notes": ("Ref db.pool:112233445566", 42, None, True, 3.14),
            },
            ["Nested list with env.var:0123456789ab duplicate"],
        ],
        "ignored_key_env.var:999999999999": 0,
    }
    result = extract_fact_ids_from_report(report)
    assert result == (
        "api.auth:abcdef012345#2",
        "db.pool:112233445566",
        "env.var:0123456789ab",
        "fake:123",
    )


def test_extract_from_report_dict_tuple_cited_fact_ids_and_empty() -> None:
    assert extract_fact_ids_from_report({}) == ()
    assert extract_fact_ids_from_report({"cited_fact_ids": []}) == ()
    assert extract_fact_ids_from_report(
        {"cited_fact_ids": ("fake:999", "env.var:0123456789ab")}
    ) == ("env.var:0123456789ab", "fake:999")


@pytest.mark.parametrize("bad_report", [None, 42, ["env.var:0123456789ab"], ("a",)])
def test_extract_from_report_fail_closed_bad_type(bad_report: object) -> None:
    with pytest.raises(ValueError):
        extract_fact_ids_from_report(bad_report)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "bad_cited",
    [
        "env.var:0123456789ab",
        {"env.var:0123456789ab": True},
        {"env.var:0123456789ab"},
        None,
        123,
        [""],
        ["   "],
        ["env.var:0123456789ab", 123],
        ("env.var:0123456789ab", None),
    ],
)
def test_extract_from_report_fail_closed_bad_cited_fact_ids(bad_cited: object) -> None:
    with pytest.raises(ValueError):
        extract_fact_ids_from_report({"cited_fact_ids": bad_cited})


# ---------------------------------------------------------------------------
# verify_report: PASS cases
# ---------------------------------------------------------------------------


def test_verify_report_pass_zero_conflicts_empty_reports() -> None:
    catalog: dict[str, object] = {"facts_by_id": {}}
    for empty_report in ("", {}):
        res = verify_report(catalog, empty_report, min_citations=0)
        assert isinstance(res, VerificationResult)
        assert res.passed is True
        assert res.cited_fact_ids == ()
        assert res.valid_cited_fact_ids == ()
        assert res.hallucinated_fact_ids == ()
        assert res.dropped_core_conflicts == ()
        assert res.summary == (
            "PASS: 0 valid citation(s), 0 hallucinated, 0 dropped core conflict(s)."
        )


def test_verify_report_pass_all_core_conflicts_cited_and_non_core_ignored() -> None:
    catalog: dict[str, object] = {
        "facts_by_id": {
            "api.auth:0123456789ab": {"scope": "core", "status": "conflict"},
            "db.pool:abcdef012345#2": {"scope": "core", "status": "conflict"},
            "ui.theme:111111111111": {"scope": "peripheral", "status": "conflict"},
            "api.rate:222222222222": {"scope": "core", "status": "verified"},
            "misc.note:333333333333": {"status": "conflict"},
        }
    }
    report = (
        "Core conflicts identified:\n"
        "- `api.auth:0123456789ab`\n"
        "- `db.pool:abcdef012345#2`\n"
        "- Context: `api.rate:222222222222`\n"
    )
    res = verify_report(catalog, report, require_all_core_conflicts=True, min_citations=0)
    assert res.passed is True
    assert res.cited_fact_ids == (
        "api.auth:0123456789ab",
        "api.rate:222222222222",
        "db.pool:abcdef012345#2",
    )
    assert res.valid_cited_fact_ids == res.cited_fact_ids
    assert res.hallucinated_fact_ids == ()
    assert res.dropped_core_conflicts == ()
    assert res.summary == (
        "PASS: 3 valid citation(s), 0 hallucinated, 0 dropped core conflict(s)."
    )


# ---------------------------------------------------------------------------
# verify_report: v2.0 default mode (require_all_core_conflicts=False)
# ---------------------------------------------------------------------------


def test_verify_report_default_allows_omitted_core_conflicts() -> None:
    catalog: dict[str, object] = {
        "facts_by_id": {
            "api.auth:aaaaaaaaaaaa": {"scope": "core", "status": "conflict"},
            "db.pool:bbbbbbbbbbbb": {"scope": "core", "status": "conflict"},
            "api.rate:222222222222": {"scope": "core", "status": "verified"},
        },
        "subcategories": {
            "reconcile.core_conflicts": [
                {"fact_id": "sec.tls:cccccccccccc"},
            ]
        },
    }
    report = "Focused PR review citing only `api.rate:222222222222`."

    for res in (
        verify_report(catalog, report),
        verify_report(catalog, report, require_all_core_conflicts=False),
    ):
        assert res.passed is True
        assert res.cited_fact_ids == ("api.rate:222222222222",)
        assert res.valid_cited_fact_ids == ("api.rate:222222222222",)
        assert res.hallucinated_fact_ids == ()
        assert res.dropped_core_conflicts == ()
        assert res.summary == (
            "PASS: 1 valid citation(s), 0 hallucinated, 0 dropped core conflict(s)."
        )


def test_verify_report_default_still_fails_on_hallucinated_citation() -> None:
    catalog: dict[str, object] = {
        "facts_by_id": {
            "api.auth:aaaaaaaaaaaa": {"scope": "core", "status": "conflict"},
            "api.rate:222222222222": {"scope": "core", "status": "verified"},
        }
    }
    md_res = verify_report(
        catalog,
        "Valid `api.rate:222222222222` and invented `api.ghost:ffffffffffff`.",
    )
    assert md_res.passed is False
    assert md_res.valid_cited_fact_ids == ("api.rate:222222222222",)
    assert md_res.hallucinated_fact_ids == ("api.ghost:ffffffffffff",)
    assert md_res.dropped_core_conflicts == ()
    assert md_res.summary == "FAIL: 1 hallucinated fact_id(s): api.ghost:ffffffffffff."

    dict_res = verify_report(
        catalog,
        {"cited_fact_ids": ["fake:123"], "body": "Omitted core conflict."},
        require_all_core_conflicts=False,
        min_citations=0,
    )
    assert dict_res.passed is False
    assert dict_res.valid_cited_fact_ids == ()
    assert dict_res.hallucinated_fact_ids == ("fake:123",)
    assert dict_res.dropped_core_conflicts == ()
    assert dict_res.summary == "FAIL: 1 hallucinated fact_id(s): fake:123."


# ---------------------------------------------------------------------------
# verify_report: FAIL cases
# ---------------------------------------------------------------------------


def test_verify_report_fail_hallucinated_id_in_markdown() -> None:
    catalog: dict[str, object] = {
        "facts_by_id": {
            "api.auth:0123456789ab": {"scope": "core", "status": "verified"},
        }
    }
    report = "Cited `api.auth:0123456789ab` and invented `api.ghost:ffffffffffff`."
    res = verify_report(catalog, report)
    assert res.passed is False
    assert res.valid_cited_fact_ids == ("api.auth:0123456789ab",)
    assert res.hallucinated_fact_ids == ("api.ghost:ffffffffffff",)
    assert res.dropped_core_conflicts == ()
    assert res.summary == "FAIL: 1 hallucinated fact_id(s): api.ghost:ffffffffffff."


def test_verify_report_fail_hallucinated_fake_id_in_dict() -> None:
    catalog: dict[str, object] = {
        "facts_by_id": {
            "api.auth:0123456789ab": {"scope": "core", "status": "conflict"},
        }
    }
    report: dict[str, object] = {
        "cited_fact_ids": ["api.auth:0123456789ab", "fake:123"],
    }
    res = verify_report(catalog, report)
    assert res.passed is False
    assert res.valid_cited_fact_ids == ("api.auth:0123456789ab",)
    assert res.hallucinated_fact_ids == ("fake:123",)
    assert res.dropped_core_conflicts == ()
    assert res.summary == "FAIL: 1 hallucinated fact_id(s): fake:123."


def test_verify_report_fail_dropped_core_conflict() -> None:
    catalog: dict[str, object] = {
        "facts_by_id": {
            "db.pool:bbbbbbbbbbbb": {"scope": "core", "status": "conflict"},
            "api.auth:aaaaaaaaaaaa": {"scope": "core", "status": "conflict"},
        }
    }
    res = verify_report(
        catalog,
        "Only citing `db.pool:bbbbbbbbbbbb`",
        require_all_core_conflicts=True,
    )
    assert res.passed is False
    assert res.valid_cited_fact_ids == ("db.pool:bbbbbbbbbbbb",)
    assert res.hallucinated_fact_ids == ()
    assert res.dropped_core_conflicts == ("api.auth:aaaaaaaaaaaa",)
    assert res.summary == "FAIL: 1 dropped core conflict(s): api.auth:aaaaaaaaaaaa."


def test_verify_report_fail_both_hallucinated_and_dropped() -> None:
    catalog: dict[str, object] = {
        "facts_by_id": {
            "api.auth:aaaaaaaaaaaa": {"scope": "core", "status": "conflict"},
            "db.pool:bbbbbbbbbbbb": {"scope": "core", "status": "conflict"},
        }
    }
    report: dict[str, object] = {
        "cited_fact_ids": ["fake:123"],
        "body": "Also hallucinated `net.tls:cccccccccccc`",
    }
    res = verify_report(catalog, report, require_all_core_conflicts=True, min_citations=0)
    assert res.passed is False
    assert res.valid_cited_fact_ids == ()
    assert res.hallucinated_fact_ids == ("fake:123", "net.tls:cccccccccccc")
    assert res.dropped_core_conflicts == (
        "api.auth:aaaaaaaaaaaa",
        "db.pool:bbbbbbbbbbbb",
    )
    assert res.summary == (
        "FAIL: 2 hallucinated fact_id(s): fake:123, net.tls:cccccccccccc; "
        "2 dropped core conflict(s): api.auth:aaaaaaaaaaaa, db.pool:bbbbbbbbbbbb."
    )


# ---------------------------------------------------------------------------
# verify_report: subcategories["reconcile.core_conflicts"] unioning
# ---------------------------------------------------------------------------


def test_verify_report_subcategories_core_conflicts_unioning() -> None:
    catalog: dict[str, object] = {
        "facts_by_id": {
            "api.auth:aaaaaaaaaaaa": {"scope": "core", "status": "conflict"},
            "sec.tls:bbbbbbbbbbbb": {"scope": "auxiliary", "status": "open"},
        },
        "subcategories": {
            "reconcile.core_conflicts": [
                {"fact_id": "api.auth:aaaaaaaaaaaa"},
                {"fact_id": "  sec.tls:bbbbbbbbbbbb  "},
                {"fact_id": ""},
                {"note": "entry without fact_id"},
            ]
        },
    }
    # Missing sec.tls -> FAIL in strict audit mode
    fail_res = verify_report(
        catalog,
        "Cited `api.auth:aaaaaaaaaaaa`",
        require_all_core_conflicts=True,
    )
    assert fail_res.passed is False
    assert fail_res.dropped_core_conflicts == ("sec.tls:bbbbbbbbbbbb",)

    # Citing both -> PASS in strict audit mode
    pass_res = verify_report(
        catalog,
        "Cited `api.auth:aaaaaaaaaaaa` and `sec.tls:bbbbbbbbbbbb`",
        require_all_core_conflicts=True,
    )
    assert pass_res.passed is True
    assert pass_res.dropped_core_conflicts == ()


def test_verify_report_subcategories_without_core_conflicts_key() -> None:
    catalog: dict[str, object] = {
        "facts_by_id": {},
        "subcategories": {"other.bucket": []},
    }
    res = verify_report(catalog, "", require_all_core_conflicts=True, min_citations=0)
    assert res.passed is True


# ---------------------------------------------------------------------------
# VerificationResult immutability & to_dict() JSON serializability
# ---------------------------------------------------------------------------


def test_verification_result_frozen_and_to_dict_json_serializable() -> None:
    catalog: dict[str, object] = {
        "facts_by_id": {
            "api.auth:0123456789ab": {"scope": "core", "status": "conflict"},
        }
    }
    res = verify_report(catalog, "Cited `api.auth:0123456789ab`")

    with pytest.raises(FrozenInstanceError):
        res.passed = False  # type: ignore[misc]

    as_dict = res.to_dict()
    assert as_dict == {
        "passed": True,
        "cited_fact_ids": ["api.auth:0123456789ab"],
        "valid_cited_fact_ids": ["api.auth:0123456789ab"],
        "hallucinated_fact_ids": [],
        "dropped_core_conflicts": [],
        "malformed_citations": [],
        "summary": "PASS: 1 valid citation(s), 0 hallucinated, 0 dropped core conflict(s).",
    }
    for key in (
        "cited_fact_ids",
        "valid_cited_fact_ids",
        "hallucinated_fact_ids",
        "dropped_core_conflicts",
    ):
        assert isinstance(as_dict[key], list)

    encoded = json.dumps(as_dict)
    assert json.loads(encoded) == as_dict


# ---------------------------------------------------------------------------
# verify_report: fail-closed ValueError cases
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad_catalog",
    [
        None,
        [],
        "not a dict",
        {},
        {"facts_by_id": None},
        {"facts_by_id": []},
        {"facts_by_id": {"": {}}},
        {"facts_by_id": {"   ": {}}},
        {"facts_by_id": {123: {}}},
        {"facts_by_id": {"api.auth:0123456789ab": "not a dict"}},
        {"facts_by_id": {"api.auth:0123456789ab": None}},
        {"facts_by_id": {}, "subcategories": None},
        {"facts_by_id": {}, "subcategories": []},
        {"facts_by_id": {}, "subcategories": {"reconcile.core_conflicts": None}},
        {"facts_by_id": {}, "subcategories": {"reconcile.core_conflicts": ()}},
        {"facts_by_id": {}, "subcategories": {"reconcile.core_conflicts": {}}},
        {"facts_by_id": {}, "subcategories": {"reconcile.core_conflicts": ["not a dict"]}},
        {"facts_by_id": {}, "subcategories": {"reconcile.core_conflicts": [None]}},
    ],
)
def test_verify_report_fail_closed_bad_catalog(bad_catalog: object) -> None:
    with pytest.raises(ValueError):
        verify_report(bad_catalog, "")  # type: ignore[arg-type]


def test_verify_report_fail_closed_propagates_bad_report() -> None:
    catalog: dict[str, object] = {"facts_by_id": {}}
    with pytest.raises(ValueError):
        verify_report(catalog, None)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        verify_report(catalog, {"cited_fact_ids": "not-a-list"})


@pytest.mark.parametrize("bad_flag", [1, 0, "true", "false", None, [], {}])
def test_verify_report_fail_closed_non_bool_require_all_core_conflicts(
    bad_flag: object,
) -> None:
    catalog: dict[str, object] = {"facts_by_id": {}}
    with pytest.raises(ValueError):
        verify_report(
            catalog,
            "",
            require_all_core_conflicts=bad_flag,  # type: ignore[arg-type]
        )


def test_v22_min_citations_default_fails_zero() -> None:
    catalog: dict[str, object] = {"facts_by_id": {}}
    res = verify_report(catalog, "No citations here.")
    assert res.passed is False
    assert res.valid_cited_fact_ids == ()
    assert "insufficient" in res.summary.lower()


def test_v22_min_citations_rejects_bool_and_negative() -> None:
    catalog: dict[str, object] = {"facts_by_id": {}}
    with pytest.raises(ValueError):
        verify_report(catalog, "", min_citations=-1)
    with pytest.raises(ValueError):
        verify_report(catalog, "", min_citations=True)  # type: ignore[arg-type]


def test_v22_malformed_citations_fail_closed_even_when_min_zero() -> None:
    catalog: dict[str, object] = {
        "facts_by_id": {"hotspots.complexity:14b7e32688aa": {"scope": "core", "status": "gap"}}
    }
    bad_dup = "Hotspot [hotspots.complexity:hotspots.complexity:14b7e32688aa]"
    res = verify_report(catalog, bad_dup, min_citations=0)
    assert res.passed is False
    assert len(res.malformed_citations) >= 1
    bad_hash = "Hotspot [hotspots.complexity:badhash]"
    res2 = verify_report(catalog, bad_hash, min_citations=0)
    assert res2.passed is False
    assert len(res2.malformed_citations) >= 1
