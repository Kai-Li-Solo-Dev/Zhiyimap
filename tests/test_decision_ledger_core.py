"""Grading test suite for Unit 7: decision_ledger_core."""

from __future__ import annotations

from dataclasses import FrozenInstanceError, fields
import json
import pytest

from decision_ledger_core import (
    ALLOWED_SCOPES,
    ALL_SCOPES,
    CONSTRAINT_FILENAMES,
    HASH_HEX_LENGTH,
    RawSignal,
    inventory_constraint_files,
    validate_decision_ledger,
)

H1 = "0123456789ab"
H2 = "fedcba987654"
H3 = "abcdef012345"
H4 = "111122223333"


# ---------------------------------------------------------------------------
# Constants & RawSignal schema
# ---------------------------------------------------------------------------


def test_constants_exact_values() -> None:
    assert ALLOWED_SCOPES == frozenset({"core", "tests", "examples", "docs"})
    assert ALL_SCOPES == frozenset({"ignored", "core", "tests", "examples", "docs"})
    assert CONSTRAINT_FILENAMES == frozenset(
        {
            "AGENTS.md",
            "CLAUDE.md",
            "CONTRIBUTING.md",
            "SKILL.md",
            "acceptance.json",
            "zhiyi.toml",
            ".intake-decisions.json",
            ".cursorrules",
            ".clinerules",
            "copilot-instructions.md",
        }
    )
    assert HASH_HEX_LENGTH == 12


def test_raw_signal_schema_and_immutability() -> None:
    field_names = tuple(f.name for f in fields(RawSignal))
    assert field_names == (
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
    sig = RawSignal(
        category="constraints",
        subcategory="constraints.rules",
        scope="core",
        status="verified",
        source_ref="AGENTS.md",
        summary="Constraint file AGENTS.md (AGENTS.md) verified",
        join_keys=("AGENTS.md",),
        raw_fingerprint_input=f"constraint_file|AGENTS.md|core|{H1}",
        data={"path": "AGENTS.md", "basename": "AGENTS.md", "file_hash": H1},
    )
    with pytest.raises(FrozenInstanceError):
        sig.status = "stale"  # type: ignore[misc]


# ---------------------------------------------------------------------------
# inventory_constraint_files
# ---------------------------------------------------------------------------


def test_inventory_matches_all_constraint_basenames_in_lexicographical_order() -> None:
    path_scopes = {
        "z/zhiyi.toml": "core",
        "AGENTS.md": "core",
        "docs/CLAUDE.md": "docs",
        "CONTRIBUTING.md": "docs",
        "skills/foo/SKILL.md": "examples",
        "tests/acceptance.json": "tests",
        ".intake-decisions.json": "core",
        ".cursorrules": "core",
        "sub/.clinerules": "core",
        ".github/copilot-instructions.md": "docs",
        # Non-matching files that must be excluded
        "README.md": "docs",
        "src/app.py": "core",
        "MY_AGENTS.md": "core",
        "AGENTS.md.bak": "core",
        "agents.md": "core",
    }
    file_hashes = {path: H1 for path in path_scopes}

    signals = inventory_constraint_files(path_scopes, file_hashes)
    assert isinstance(signals, tuple)

    expected_paths = sorted(
        [
            "z/zhiyi.toml",
            "AGENTS.md",
            "docs/CLAUDE.md",
            "CONTRIBUTING.md",
            "skills/foo/SKILL.md",
            "tests/acceptance.json",
            ".intake-decisions.json",
            ".cursorrules",
            "sub/.clinerules",
            ".github/copilot-instructions.md",
        ]
    )
    assert [s.source_ref for s in signals] == expected_paths
    assert len(signals) == len(CONSTRAINT_FILENAMES)

    for sig in signals:
        basename = sig.source_ref.rsplit("/", 1)[-1]
        expected_scope = path_scopes[sig.source_ref]
        assert sig.category == "constraints"
        assert sig.subcategory == "constraints.rules"
        assert sig.scope == expected_scope
        assert sig.status == "verified"
        assert sig.summary == f"Constraint file {sig.source_ref} ({basename}) verified"
        assert sig.join_keys == (sig.source_ref,)
        assert sig.raw_fingerprint_input == f"constraint_file|{sig.source_ref}|{expected_scope}|{H1}"
        assert sig.data == {
            "path": sig.source_ref,
            "basename": basename,
            "file_hash": H1,
        }


def test_inventory_ignores_ignored_scope_even_without_hash() -> None:
    path_scopes = {
        "AGENTS.md": "ignored",
        "vendor/CLAUDE.md": "ignored",
        "docs/CONTRIBUTING.md": "docs",
    }
    file_hashes = {"docs/CONTRIBUTING.md": H2}

    signals = inventory_constraint_files(path_scopes, file_hashes)
    assert len(signals) == 1
    assert signals[0].source_ref == "docs/CONTRIBUTING.md"
    assert signals[0].status == "verified"


def test_inventory_empty_when_no_matches() -> None:
    signals = inventory_constraint_files({"src/main.py": "core"}, {"src/main.py": H1})
    assert signals == ()


@pytest.mark.parametrize(
    "bad_hash",
    [
        None,  # missing key
        "",
        "0123456789a",  # 11 chars
        "0123456789abc",  # 13 chars
        "0123456789AB",  # uppercase hex
        "0123456789ag",  # non-hex
        f"{H1}\n",  # trailing newline
        f" {H1}",  # leading space
    ],
)
def test_inventory_missing_or_invalid_hash_emits_unknown(bad_hash: str | None) -> None:
    path_scopes = {"sub/AGENTS.md": "core"}
    file_hashes = {} if bad_hash is None else {"sub/AGENTS.md": bad_hash}

    signals = inventory_constraint_files(path_scopes, file_hashes)
    assert len(signals) == 1
    sig = signals[0]
    assert sig.category == "constraints"
    assert sig.subcategory == "constraints.unknowns"
    assert sig.scope == "core"
    assert sig.status == "unknown"
    assert sig.source_ref == "sub/AGENTS.md"
    assert sig.summary == "Constraint file sub/AGENTS.md (AGENTS.md) has missing or invalid file hash"
    assert sig.join_keys == ("sub/AGENTS.md",)
    assert sig.raw_fingerprint_input == "constraint_file_unknown|sub/AGENTS.md|core|missing_or_invalid_file_hash"
    assert sig.data == {
        "path": "sub/AGENTS.md",
        "basename": "AGENTS.md",
        "reason": "missing_or_invalid_file_hash",
    }


# ---------------------------------------------------------------------------
# inventory_constraint_files fail-closed ValueError cases
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad_path_scopes",
    [
        None,
        [],
        "AGENTS.md",
        {"": "core"},
        {"   ": "core"},
        {123: "core"},
        {"AGENTS.md": "unknown_scope"},
        {"AGENTS.md": "CORE"},
        {"AGENTS.md": None},
        {"AGENTS.md": 1},
    ],
)
def test_inventory_rejects_invalid_path_scopes(bad_path_scopes: object) -> None:
    with pytest.raises(ValueError):
        inventory_constraint_files(bad_path_scopes, {})  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "bad_file_hashes",
    [
        None,
        [],
        "hashes",
        {"": H1},
        {"\t ": H1},
        {42: H1},
        {"AGENTS.md": None},
        {"AGENTS.md": 123456},
    ],
)
def test_inventory_rejects_invalid_file_hashes(bad_file_hashes: object) -> None:
    with pytest.raises(ValueError):
        inventory_constraint_files({"AGENTS.md": "core"}, bad_file_hashes)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# validate_decision_ledger: valid ledgers & status precedence
# ---------------------------------------------------------------------------


def test_ledger_empty_decisions_returns_empty_tuple() -> None:
    ledger = json.dumps({"decisions": []})
    result = validate_decision_ledger(".intake-decisions.json", "core", ledger, {})
    assert result == ()


def test_ledger_verified_decision_with_sorted_targets_and_default_rationale() -> None:
    ledger = json.dumps(
        {
            "decisions": [
                {
                    "id": "DEC-001",
                    "summary": "Keep parser pure",
                    "targets": {
                        "src/z.py": H2,
                        "src/a.py": H1,
                    },
                }
            ]
        }
    )
    signals = validate_decision_ledger(
        ".intake-decisions.json",
        "core",
        ledger,
        {"src/a.py": H1, "src/z.py": H2},
    )
    assert len(signals) == 1
    sig = signals[0]
    assert sig.category == "constraints"
    assert sig.subcategory == "constraints.decisions"
    assert sig.scope == "core"
    assert sig.status == "verified"
    assert sig.source_ref == ".intake-decisions.json#DEC-001"
    assert sig.summary == "Decision DEC-001 (verified): Keep parser pure"
    assert sig.join_keys == ("DEC-001", "src/a.py", "src/z.py")
    assert (
        sig.raw_fingerprint_input
        == f"decision|.intake-decisions.json|DEC-001|verified|src/a.py={H1},src/z.py={H2}"
    )
    assert sig.data == {
        "decision_id": "DEC-001",
        "decision_summary": "Keep parser pure",
        "rationale": "",
        "matched_targets": ["src/a.py", "src/z.py"],
        "drifted_targets": [],
        "missing_targets": [],
        "invalid_actual_hashes": [],
    }


def test_ledger_stale_via_drift_and_explicit_rationale() -> None:
    ledger = json.dumps(
        {
            "decisions": [
                {
                    "id": "DEC-002",
                    "summary": "Pin schema v2",
                    "rationale": "Downstream consumers rely on v2 fields",
                    "targets": {
                        "src/schema.py": H1,
                        "src/types.py": H2,
                    },
                }
            ]
        }
    )
    signals = validate_decision_ledger(
        "docs/.intake-decisions.json",
        "docs",
        ledger,
        {"src/schema.py": H3, "src/types.py": H2},
    )
    assert len(signals) == 1
    sig = signals[0]
    assert sig.subcategory == "constraints.decisions"
    assert sig.scope == "docs"
    assert sig.status == "stale"
    assert sig.source_ref == "docs/.intake-decisions.json#DEC-002"
    assert sig.summary == "Decision DEC-002 (stale): Pin schema v2"
    assert sig.join_keys == ("DEC-002", "src/schema.py", "src/types.py")
    assert (
        sig.raw_fingerprint_input
        == f"decision|docs/.intake-decisions.json|DEC-002|stale|src/schema.py={H1},src/types.py={H2}"
    )
    assert sig.data == {
        "decision_id": "DEC-002",
        "decision_summary": "Pin schema v2",
        "rationale": "Downstream consumers rely on v2 fields",
        "matched_targets": ["src/types.py"],
        "drifted_targets": [{"path": "src/schema.py", "expected": H1, "actual": H3}],
        "missing_targets": [],
        "invalid_actual_hashes": [],
    }


def test_ledger_stale_via_missing_target() -> None:
    ledger = json.dumps(
        {
            "decisions": [
                {
                    "id": "DEC-003",
                    "summary": "Track config file",
                    "targets": {"config/app.toml": H1},
                }
            ]
        }
    )
    signals = validate_decision_ledger(".intake-decisions.json", "core", ledger, {})
    assert len(signals) == 1
    sig = signals[0]
    assert sig.status == "stale"
    assert sig.data["matched_targets"] == []
    assert sig.data["drifted_targets"] == []
    assert sig.data["missing_targets"] == ["config/app.toml"]
    assert sig.data["invalid_actual_hashes"] == []


def test_ledger_unknown_via_invalid_actual_hash_overrides_stale() -> None:
    ledger = json.dumps(
        {
            "decisions": [
                {
                    "id": "DEC-004",
                    "summary": "Mixed target states",
                    "targets": {
                        "d_missing.py": H1,
                        "c_drifted.py": H2,
                        "b_invalid.py": H3,
                        "a_matched.py": H4,
                    },
                }
            ]
        }
    )
    signals = validate_decision_ledger(
        ".intake-decisions.json",
        "core",
        ledger,
        {
            "a_matched.py": H4,
            "b_invalid.py": "NOT-A-HASH!!",
            "c_drifted.py": H1,
        },
    )
    assert len(signals) == 1
    sig = signals[0]
    assert sig.subcategory == "constraints.decisions"
    assert sig.status == "unknown"
    assert sig.summary == "Decision DEC-004 (unknown): Mixed target states"
    assert sig.join_keys == ("DEC-004", "a_matched.py", "b_invalid.py", "c_drifted.py", "d_missing.py")
    assert sig.data == {
        "decision_id": "DEC-004",
        "decision_summary": "Mixed target states",
        "rationale": "",
        "matched_targets": ["a_matched.py"],
        "drifted_targets": [{"path": "c_drifted.py", "expected": H2, "actual": H1}],
        "missing_targets": ["d_missing.py"],
        "invalid_actual_hashes": [{"path": "b_invalid.py", "actual": "NOT-A-HASH!!"}],
    }


def test_ledger_preserves_input_order_across_mixed_entries() -> None:
    ledger = json.dumps(
        {
            "decisions": [
                {"id": "DEC-B", "summary": "Second alphabetically", "targets": {"b.py": H1}},
                "not-a-dict",
                {"id": "DEC-B", "summary": "Duplicate", "targets": {"b.py": H1}},
                {"id": "DEC-A", "summary": "First alphabetically", "targets": {"a.py": H2}},
            ]
        }
    )
    signals = validate_decision_ledger(
        ".intake-decisions.json",
        "core",
        ledger,
        {"a.py": H2, "b.py": H1},
    )
    assert len(signals) == 4
    assert [s.source_ref for s in signals] == [
        ".intake-decisions.json#DEC-B",
        ".intake-decisions.json#index:1",
        ".intake-decisions.json#DEC-B",
        ".intake-decisions.json#DEC-A",
    ]
    assert [s.status for s in signals] == ["verified", "unknown", "unknown", "verified"]
    assert [s.subcategory for s in signals] == [
        "constraints.decisions",
        "constraints.unknowns",
        "constraints.unknowns",
        "constraints.decisions",
    ]


# ---------------------------------------------------------------------------
# validate_decision_ledger: malformed JSON & top-level structure
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw_json", "expected_detail"),
    [
        ("{not valid json", "json_decode_error"),
        ("", "json_decode_error"),
        ("[]", "root_not_object"),
        ('"just a string"', "root_not_object"),
        ("123", "root_not_object"),
        ("{}", "missing_decisions_key"),
        ('{"other": []}', "missing_decisions_key"),
        ('{"decisions": {}}', "decisions_not_list"),
        ('{"decisions": null}', "decisions_not_list"),
        ('{"decisions": "none"}', "decisions_not_list"),
    ],
)
def test_ledger_invalid_json_or_structure_emits_single_unknown(
    raw_json: str, expected_detail: str
) -> None:
    signals = validate_decision_ledger(".intake-decisions.json", "core", raw_json, {})
    assert len(signals) == 1
    sig = signals[0]
    assert sig.category == "constraints"
    assert sig.subcategory == "constraints.unknowns"
    assert sig.scope == "core"
    assert sig.status == "unknown"
    assert sig.source_ref == ".intake-decisions.json"
    assert sig.summary == f"Decision ledger .intake-decisions.json is invalid: {expected_detail}"
    assert sig.join_keys == (".intake-decisions.json",)
    assert sig.raw_fingerprint_input == f"ledger_invalid|.intake-decisions.json|{expected_detail}"
    assert sig.data == {"reason": "invalid_ledger_json", "detail": expected_detail}


# ---------------------------------------------------------------------------
# validate_decision_ledger: malformed entries & duplicate IDs
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("entry", "expected_ref", "expected_detail"),
    [
        ("bad", "index:0", "entry_not_object"),
        (123, "index:0", "entry_not_object"),
        ({"summary": "No id", "targets": {"a.py": H1}}, "index:0", "invalid_id"),
        ({"id": "", "summary": "Empty id", "targets": {"a.py": H1}}, "index:0", "invalid_id"),
        ({"id": "   ", "summary": "WS id", "targets": {"a.py": H1}}, "index:0", "invalid_id"),
        ({"id": " DEC-1", "summary": "Padded id", "targets": {"a.py": H1}}, "index:0", "invalid_id"),
        ({"id": 42, "summary": "Int id", "targets": {"a.py": H1}}, "index:0", "invalid_id"),
        ({"id": "DEC-1", "targets": {"a.py": H1}}, "DEC-1", "invalid_summary"),
        ({"id": "DEC-1", "summary": "  ", "targets": {"a.py": H1}}, "DEC-1", "invalid_summary"),
        ({"id": "DEC-1", "summary": 123, "targets": {"a.py": H1}}, "DEC-1", "invalid_summary"),
        ({"id": "DEC-1", "summary": "No targets"}, "DEC-1", "invalid_targets"),
        ({"id": "DEC-1", "summary": "Empty targets", "targets": {}}, "DEC-1", "invalid_targets"),
        ({"id": "DEC-1", "summary": "List targets", "targets": ["a.py"]}, "DEC-1", "invalid_targets"),
        ({"id": "DEC-1", "summary": "Bad target path", "targets": {"/abs.py": H1}}, "DEC-1", "invalid_targets"),
        ({"id": "DEC-1", "summary": "Parent segment", "targets": {"a/../b.py": H1}}, "DEC-1", "invalid_targets"),
        ({"id": "DEC-1", "summary": "Backslash path", "targets": {"a\\b.py": H1}}, "DEC-1", "invalid_targets"),
        ({"id": "DEC-1", "summary": "Bad hash", "targets": {"a.py": "UPPERCASE123"}}, "DEC-1", "invalid_targets"),
        ({"id": "DEC-1", "summary": "Newline hash", "targets": {"a.py": f"{H1}\n"}}, "DEC-1", "invalid_targets"),
        (
            {"id": "DEC-1", "summary": "Bad rationale", "targets": {"a.py": H1}, "rationale": None},
            "DEC-1",
            "invalid_rationale",
        ),
        (
            {"id": "DEC-1", "summary": "Bad rationale list", "targets": {"a.py": H1}, "rationale": ["a"]},
            "DEC-1",
            "invalid_rationale",
        ),
    ],
)
def test_ledger_malformed_entry_emits_unknown(
    entry: object, expected_ref: str, expected_detail: str
) -> None:
    ledger = json.dumps({"decisions": [entry]})
    signals = validate_decision_ledger(".intake-decisions.json", "core", ledger, {})
    assert len(signals) == 1
    sig = signals[0]
    assert sig.category == "constraints"
    assert sig.subcategory == "constraints.unknowns"
    assert sig.scope == "core"
    assert sig.status == "unknown"
    assert sig.source_ref == f".intake-decisions.json#{expected_ref}"
    assert sig.summary == f"Malformed decision entry at index 0 in .intake-decisions.json: {expected_detail}"
    assert sig.join_keys == (".intake-decisions.json",)
    assert sig.raw_fingerprint_input == f"decision_malformed|.intake-decisions.json|0|{expected_detail}"
    assert sig.data == {
        "reason": "malformed_decision_entry",
        "index": 0,
        "detail": expected_detail,
    }


def test_ledger_duplicate_decision_id_emits_unknown() -> None:
    ledger = json.dumps(
        {
            "decisions": [
                {"id": "DEC-DUP", "summary": "First", "targets": {"a.py": H1}},
                {"id": "DEC-DUP", "summary": "Second", "targets": {"b.py": H2}},
            ]
        }
    )
    signals = validate_decision_ledger(
        ".intake-decisions.json",
        "tests",
        ledger,
        {"a.py": H1, "b.py": H2},
    )
    assert len(signals) == 2
    assert signals[0].status == "verified"
    dup = signals[1]
    assert dup.category == "constraints"
    assert dup.subcategory == "constraints.unknowns"
    assert dup.scope == "tests"
    assert dup.status == "unknown"
    assert dup.source_ref == ".intake-decisions.json#DEC-DUP"
    assert dup.summary == "Duplicate decision id DEC-DUP at index 1 in .intake-decisions.json"
    assert dup.join_keys == (".intake-decisions.json", "DEC-DUP")
    assert dup.raw_fingerprint_input == "decision_duplicate|.intake-decisions.json|DEC-DUP|1"
    assert dup.data == {
        "reason": "duplicate_decision_id",
        "decision_id": "DEC-DUP",
        "index": 1,
    }


def test_malformed_entry_does_not_register_id_for_duplicate_check() -> None:
    ledger = json.dumps(
        {
            "decisions": [
                {"id": "DEC-X", "summary": "Missing targets"},
                {"id": "DEC-X", "summary": "Valid second", "targets": {"a.py": H1}},
            ]
        }
    )
    signals = validate_decision_ledger(".intake-decisions.json", "core", ledger, {"a.py": H1})
    assert len(signals) == 2
    assert signals[0].data["reason"] == "malformed_decision_entry"
    assert signals[1].subcategory == "constraints.decisions"
    assert signals[1].status == "verified"


# ---------------------------------------------------------------------------
# validate_decision_ledger: fail-closed ValueError cases
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad_path",
    [
        "",
        "   ",
        " .intake-decisions.json",
        ".intake-decisions.json ",
        "/.intake-decisions.json",
        "dir/.intake-decisions.json/",
        "dir\\.intake-decisions.json",
        "dir//.intake-decisions.json",
        "..",
        "../.intake-decisions.json",
        "a/../.intake-decisions.json",
        "a/..",
        None,
        123,
    ],
)
def test_ledger_rejects_invalid_rel_path(bad_path: object) -> None:
    with pytest.raises(ValueError):
        validate_decision_ledger(bad_path, "core", '{"decisions": []}', {})  # type: ignore[arg-type]


def test_ledger_allows_double_dot_inside_filename_not_segment() -> None:
    signals = validate_decision_ledger("docs/a..b.json", "docs", '{"decisions": []}', {})
    assert signals == ()


@pytest.mark.parametrize("bad_scope", ["ignored", "unknown", "CORE", "", None, 1])
def test_ledger_rejects_invalid_scope(bad_scope: object) -> None:
    with pytest.raises(ValueError):
        validate_decision_ledger(".intake-decisions.json", bad_scope, '{"decisions": []}', {})  # type: ignore[arg-type]


@pytest.mark.parametrize("bad_json_text", [None, 123, {}, []])
def test_ledger_rejects_non_string_json_text(bad_json_text: object) -> None:
    with pytest.raises(ValueError):
        validate_decision_ledger(".intake-decisions.json", "core", bad_json_text, {})  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "bad_file_hashes",
    [
        None,
        [],
        {"": H1},
        {"   ": H1},
        {1: H1},
        {"a.py": None},
        {"a.py": 123},
    ],
)
def test_ledger_rejects_invalid_file_hashes(bad_file_hashes: object) -> None:
    with pytest.raises(ValueError):
        validate_decision_ledger(".intake-decisions.json", "core", '{"decisions": []}', bad_file_hashes)  # type: ignore[arg-type]


def test_v22_build_and_merge_decisions_roundtrip() -> None:
    from zhiyimap.units.decision_ledger_core import build_decision_entry, merge_decisions

    entry = build_decision_entry(
        decision_id="DEC-001",
        action="waive",
        summary="Accept intentional complexity in parser",
        targets={"zhiyimap/cli.py": "0123456789ab"},
        rationale="Thin glue layer",
        decided_by="human",
    )
    ledger_json = merge_decisions(None, entry)
    signals = validate_decision_ledger(
        ".intake-decisions.json", "core", ledger_json, {"zhiyimap/cli.py": "0123456789ab"}
    )
    assert len(signals) == 1
    assert signals[0].status == "verified"

    with pytest.raises(ValueError, match="duplicate"):
        merge_decisions(ledger_json, entry, overwrite=False)

    updated = build_decision_entry(
        decision_id="DEC-001",
        action="accept",
        summary="Updated rationale",
        targets={"zhiyimap/cli.py": "fedcba987654"},
        decided_by="human",
    )
    merged2 = merge_decisions(ledger_json, updated, overwrite=True)
    signals2 = validate_decision_ledger(
        ".intake-decisions.json", "core", merged2, {"zhiyimap/cli.py": "fedcba987654"}
    )
    assert signals2[0].status == "verified"


def test_v22_decision_entry_rejects_non_human_actor() -> None:
    from zhiyimap.units.decision_ledger_core import build_decision_entry

    with pytest.raises(ValueError, match="human"):
        build_decision_entry(
            decision_id="DEC-002",
            action="waive",
            summary="AI trying to sign",
            targets={"a.py": "0123456789ab"},
            decided_by="ai",
        )
