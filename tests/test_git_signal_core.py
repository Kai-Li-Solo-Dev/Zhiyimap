from __future__ import annotations

from dataclasses import FrozenInstanceError, fields
import pytest

from git_signal_core import (
    ALL_SCOPES,
    ALLOWED_SCOPES,
    DEFAULT_CHURN_THRESHOLD,
    DEFAULT_COCHANGE_MIN_COUNT,
    DEFAULT_COMMIT_DELIMITER,
    DEFAULT_MAX_FILES_PER_COMMIT,
    RawSignal,
    parse_git_log_name_only,
    parse_git_status_porcelain,
)


# ---------------------------------------------------------------------------
# Constants & RawSignal schema
# ---------------------------------------------------------------------------


def test_exported_constants_match_contract() -> None:
    assert ALLOWED_SCOPES == frozenset({"core", "tests", "examples", "docs"})
    assert ALL_SCOPES == frozenset({"ignored", "core", "tests", "examples", "docs"})
    assert DEFAULT_COMMIT_DELIMITER == "---COMMIT---"
    assert DEFAULT_CHURN_THRESHOLD == 3
    assert DEFAULT_COCHANGE_MIN_COUNT == 2
    assert DEFAULT_MAX_FILES_PER_COMMIT == 20


def test_raw_signal_is_frozen_nine_field_dataclass() -> None:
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
        category="git",
        subcategory="git.working_tree",
        scope="core",
        status="verified",
        source_ref="git:status",
        summary="Working tree is clean",
        join_keys=("git:status",),
        raw_fingerprint_input="git:working_tree:clean=True:total=0:m=0:u=0:d=0:r=0",
        data={"is_clean": True},
    )
    with pytest.raises(FrozenInstanceError):
        sig.status = "gap"  # type: ignore[misc]


# ---------------------------------------------------------------------------
# parse_git_status_porcelain: happy paths & edge cases
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("status_text", ["", "   \n\t\n  "])
def test_status_clean_working_tree(status_text: str) -> None:
    signals = parse_git_status_porcelain(status_text, {"src/a.py": "core"})
    assert len(signals) == 1
    sig = signals[0]
    assert sig.category == "git"
    assert sig.subcategory == "git.working_tree"
    assert sig.scope == "core"
    assert sig.status == "verified"
    assert sig.source_ref == "git:status"
    assert sig.summary == "Working tree is clean"
    assert sig.join_keys == ("git:status",)
    assert sig.raw_fingerprint_input == "git:working_tree:clean=True:total=0:m=0:u=0:d=0:r=0"
    assert sig.data == {
        "is_clean": True,
        "total_dirty": 0,
        "modified": [],
        "untracked": [],
        "deleted": [],
        "renamed": [],
        "by_scope": {"core": 0, "tests": 0, "examples": 0, "docs": 0},
    }


def test_status_dirty_classification_sorting_and_by_scope() -> None:
    status_text = "\n".join(
        [
            " M src/b.py",
            "A  src/a.py",
            "UU examples/demo.py",
            "?? tests/test_new.py",
            " D docs/old.md",
            "R  src/legacy.py -> src/modern.py",
            "C  examples/base.py -> examples/copy.py",
        ]
    )
    path_scopes = {
        "src/a.py": "core",
        "src/b.py": "core",
        "src/modern.py": "core",
        "tests/test_new.py": "tests",
        "docs/old.md": "docs",
        "examples/demo.py": "examples",
        "examples/copy.py": "examples",
    }
    signals = parse_git_status_porcelain(status_text, path_scopes)
    assert len(signals) == 1
    sig = signals[0]
    assert sig.status == "gap"
    assert sig.summary == (
        "Working tree has 7 dirty entries "
        "(3 modified, 1 untracked, 1 deleted, 2 renamed)"
    )
    assert sig.raw_fingerprint_input == "git:working_tree:clean=False:total=7:m=3:u=1:d=1:r=2"
    assert sig.data == {
        "is_clean": False,
        "total_dirty": 7,
        "modified": ["examples/demo.py", "src/a.py", "src/b.py"],
        "untracked": ["tests/test_new.py"],
        "deleted": ["docs/old.md"],
        "renamed": [
            {"from": "examples/base.py", "to": "examples/copy.py"},
            {"from": "src/legacy.py", "to": "src/modern.py"},
        ],
        "by_scope": {"core": 3, "tests": 1, "examples": 2, "docs": 1},
    }


def test_status_quoted_paths_backslash_normalization_and_default_core_scope() -> None:
    status_text = "\n".join(
        [
            ' M "src/my module.py"',
            '?? "docs\\user guide.md"',
            'R  "old dir\\old file.py" -> "new dir\\new file.py"',
            "A  ./src/unindexed.py",
        ]
    )
    path_scopes = {
        "docs/user guide.md": "docs",
    }
    signals = parse_git_status_porcelain(status_text, path_scopes)
    assert len(signals) == 1
    data = signals[0].data
    assert data["is_clean"] is False
    assert data["total_dirty"] == 4
    assert data["modified"] == ["src/my module.py", "src/unindexed.py"]
    assert data["untracked"] == ["docs/user guide.md"]
    assert data["renamed"] == [{"from": "old dir/old file.py", "to": "new dir/new file.py"}]
    assert data["by_scope"] == {"core": 3, "tests": 0, "examples": 0, "docs": 1}


def test_status_excludes_ignored_paths_and_deduplicates() -> None:
    status_text = "\n".join(
        [
            " M dist/bundle.js",
            "?? dist/temp.log",
            " D build/out.bin",
            "R  src/old.py -> dist/moved.py",
            " M src/app.py",
            "M  src/app.py",
            "R  src/x.py -> src/y.py",
            "R  src/x.py -> src/y.py",
        ]
    )
    path_scopes = {
        "dist/bundle.js": "ignored",
        "dist/temp.log": "ignored",
        "build/out.bin": "ignored",
        "dist/moved.py": "ignored",
        "src/app.py": "core",
        "src/y.py": "core",
    }
    signals = parse_git_status_porcelain(status_text, path_scopes)
    assert len(signals) == 1
    data = signals[0].data
    assert data["total_dirty"] == 2
    assert data["modified"] == ["src/app.py"]
    assert data["untracked"] == []
    assert data["deleted"] == []
    assert data["renamed"] == [{"from": "src/x.py", "to": "src/y.py"}]
    assert data["by_scope"] == {"core": 2, "tests": 0, "examples": 0, "docs": 0}


def test_status_all_ignored_entries_result_in_clean_working_tree() -> None:
    status_text = " M .venv/lib.py\n?? .cache/data.json\n"
    path_scopes = {".venv/lib.py": "ignored", ".cache/data.json": "ignored"}
    signals = parse_git_status_porcelain(status_text, path_scopes)
    assert len(signals) == 1
    assert signals[0].status == "verified"
    assert signals[0].data["is_clean"] is True
    assert signals[0].data["total_dirty"] == 0


def test_status_malformed_lines_emit_unknown_signals_in_order() -> None:
    bad_short = "M"
    bad_no_space = "MMsrc/a.py"
    bad_all_spaces = "   src/b.py"
    bad_empty_rename = "R  src/old.py -> "
    bad_empty_quotes = 'M  ""'
    status_text = "\n".join(
        [
            bad_short,
            " M src/ok.py",
            bad_no_space,
            bad_all_spaces,
            bad_empty_rename,
            bad_empty_quotes,
        ]
    )
    signals = parse_git_status_porcelain(status_text, {"src/ok.py": "core"})
    assert len(signals) == 6
    assert signals[0].subcategory == "git.working_tree"
    assert signals[0].data["modified"] == ["src/ok.py"]

    expected_bad = [
        bad_short,
        bad_no_space,
        bad_all_spaces,
        bad_empty_rename,
        bad_empty_quotes,
    ]
    for sig, raw_line in zip(signals[1:], expected_bad, strict=True):
        assert sig.category == "git"
        assert sig.subcategory == "git.unknowns"
        assert sig.scope == "core"
        assert sig.status == "unknown"
        assert sig.source_ref == "git:status"
        assert sig.join_keys == ("git:status",)
        assert sig.summary == f"Malformed git status porcelain line: {raw_line}"
        assert sig.raw_fingerprint_input == f"git:unknown:malformed_status_line:{raw_line}"
        assert sig.data == {"reason": "malformed_status_line", "line": raw_line}


# ---------------------------------------------------------------------------
# parse_git_status_porcelain: fail-closed ValueError cases
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("bad_text", [None, 123, b" M a.py", [" M a.py"]])
def test_status_rejects_non_str_status_text(bad_text: object) -> None:
    with pytest.raises(ValueError):
        parse_git_status_porcelain(bad_text, {})  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "bad_scopes",
    [
        None,
        [],
        {"": "core"},
        {"   ": "core"},
        {123: "core"},
        {"src/a.py": "unknown_scope"},
        {"src/a.py": 1},
        {"src/a.py": None},
    ],
)
def test_status_rejects_invalid_path_scopes(bad_scopes: object) -> None:
    with pytest.raises(ValueError):
        parse_git_status_porcelain("", bad_scopes)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# parse_git_log_name_only: unknown outcomes
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("log_text", ["", "   \n\t\n"])
def test_log_empty_returns_unknown_signal(log_text: str) -> None:
    signals = parse_git_log_name_only(log_text, {})
    assert len(signals) == 1
    sig = signals[0]
    assert sig.category == "git"
    assert sig.subcategory == "git.unknowns"
    assert sig.scope == "core"
    assert sig.status == "unknown"
    assert sig.source_ref == "git:log"
    assert sig.summary == "Git log output is empty"
    assert sig.join_keys == ("git:log",)
    assert sig.raw_fingerprint_input == "git:unknown:empty_git_log"
    assert sig.data == {"reason": "empty_git_log"}


def test_log_missing_commit_delimiter_returns_unknown_signal() -> None:
    log_text = "abc1234\nsrc/a.py\nsrc/b.py\n"
    signals = parse_git_log_name_only(log_text, {}, commit_delimiter="===END===")
    assert len(signals) == 1
    sig = signals[0]
    assert sig.category == "git"
    assert sig.subcategory == "git.unknowns"
    assert sig.scope == "core"
    assert sig.status == "unknown"
    assert sig.source_ref == "git:log"
    assert sig.summary == "Git log output is missing commit delimiter '===END==='"
    assert sig.join_keys == ("git:log",)
    assert sig.raw_fingerprint_input == "git:unknown:missing_commit_delimiter:===END==="
    assert sig.data == {"reason": "missing_commit_delimiter"}


# ---------------------------------------------------------------------------
# parse_git_log_name_only: parsing, churn, co-change, Jaccard
# ---------------------------------------------------------------------------


def test_log_commit_parsing_with_and_without_hex_hashes_and_dedup() -> None:
    log_text = "\n".join(
        [
            "ignored preamble line before first delimiter",
            "---COMMIT---",
            "a1b2c3d",
            "src/alpha.py",
            "src/alpha.py",  # duplicate within same commit
            '"src\\beta file.py"',
            "---COMMIT---",
            "0123456789abcdef0123456789abcdef01234567",
            "./src/alpha.py",
            "src/beta file.py",
            "---COMMIT---",
            "src/alpha.py",  # no hex hash; first line is directly a file path
            "docs/readme.md",
        ]
    )
    path_scopes = {
        "src/alpha.py": "core",
        "src/beta file.py": "core",
        "docs/readme.md": "docs",
    }
    signals = parse_git_log_name_only(
        log_text,
        path_scopes,
        churn_threshold=2,
        cochange_min_count=2,
    )
    churn = [s for s in signals if s.subcategory == "git.churn"]
    cochange = [s for s in signals if s.subcategory == "git.cochange"]

    assert [s.source_ref for s in churn] == ["src/alpha.py", "src/beta file.py"]
    assert churn[0].data == {"path": "src/alpha.py", "commit_count": 3, "total_commits": 3}
    assert churn[0].summary == "src/alpha.py changed in 3/3 commits"
    assert churn[0].raw_fingerprint_input == "git:churn:src/alpha.py:3:3"
    assert churn[0].join_keys == ("src/alpha.py",)

    assert len(cochange) == 1
    cc = cochange[0]
    # churn(alpha)=3, churn(beta)=2, cochange=2 -> union=3 -> jaccard=2/3=0.6667
    assert cc.source_ref == "src/alpha.py <-> src/beta file.py"
    assert cc.join_keys == ("src/alpha.py", "src/beta file.py")
    assert cc.scope == "core"
    assert cc.status == "verified"
    assert cc.summary == "src/alpha.py and src/beta file.py co-changed in 2 commits (Jaccard 0.6667)"
    assert cc.raw_fingerprint_input == "git:cochange:src/alpha.py:src/beta file.py:2:0.6667"
    assert cc.data == {
        "file_a": "src/alpha.py",
        "file_b": "src/beta file.py",
        "cochange_count": 2,
        "jaccard": 0.6667,
    }


def test_log_churn_ordering_scope_resolution_and_ignored_exclusion() -> None:
    log_text = "\n".join(
        [
            "---COMMIT---",
            "1111111",
            "src/z.py",
            "src/a.py",
            "tests/test_a.py",
            "dist/ignored.js",
            "---COMMIT---",
            "2222222",
            "src/z.py",
            "src/a.py",
            "tests/test_a.py",
            "dist/ignored.js",
            "---COMMIT---",
            "3333333",
            "tests/test_a.py",
            "dist/ignored.js",
            "---COMMIT---",
            "4444444",
            "dist/ignored.js",  # commit with only ignored file still counts in total_commits
        ]
    )
    path_scopes = {
        "tests/test_a.py": "tests",
        "dist/ignored.js": "ignored",
        # src/a.py and src/z.py omitted -> default to "core"
    }
    signals = parse_git_log_name_only(
        log_text,
        path_scopes,
        churn_threshold=2,
        cochange_min_count=10,
    )
    assert len(signals) == 3
    assert [s.source_ref for s in signals] == ["tests/test_a.py", "src/a.py", "src/z.py"]
    assert [s.scope for s in signals] == ["tests", "core", "core"]
    assert [s.data["commit_count"] for s in signals] == [3, 2, 2]
    assert all(s.data["total_commits"] == 4 for s in signals)


def test_log_cochange_core_only_isolation_and_mega_commit_skipping() -> None:
    # Commit 1 & 2: core a + core b + non-core tests/t.py + docs/d.md (2 core files -> included)
    # Commit 3 & 4: mega-commit with 4 core files (max_files_per_commit=3 -> skipped for cochange, still counted in churn!)
    # Commit 5: single core file a + tests/t.py (1 core file -> skipped for cochange)
    log_text = "\n".join(
        [
            "---COMMIT---",
            "aaaaaaa",
            "src/a.py",
            "src/b.py",
            "tests/t.py",
            "docs/d.md",
            "---COMMIT---",
            "bbbbbbb",
            "src/a.py",
            "src/b.py",
            "tests/t.py",
            "docs/d.md",
            "---COMMIT---",
            "ccccccc",
            "src/a.py",
            "src/b.py",
            "src/c.py",
            "src/d.py",
            "---COMMIT---",
            "ddddddd",
            "src/a.py",
            "src/b.py",
            "src/c.py",
            "src/d.py",
            "---COMMIT---",
            "eeeeeee",
            "src/a.py",
            "tests/t.py",
        ]
    )
    path_scopes = {
        "src/a.py": "core",
        "src/b.py": "core",
        "src/c.py": "core",
        "src/d.py": "core",
        "tests/t.py": "tests",
        "docs/d.md": "docs",
    }
    signals = parse_git_log_name_only(
        log_text,
        path_scopes,
        churn_threshold=10,
        cochange_min_count=2,
        max_files_per_commit=3,
    )
    assert len(signals) == 1
    sig = signals[0]
    assert sig.subcategory == "git.cochange"
    # churn(a)=5, churn(b)=4, cochange(a,b)=2 (commits 1 & 2 only; 3 & 4 skipped as mega-commits)
    # union = 5 + 4 - 2 = 7 -> jaccard = round(2/7, 4) = 0.2857
    assert sig.data == {
        "file_a": "src/a.py",
        "file_b": "src/b.py",
        "cochange_count": 2,
        "jaccard": 0.2857,
    }


def test_log_cochange_exact_max_files_boundary_and_ordering() -> None:
    # 3 core files with max_files_per_commit=3 -> included
    log_text = "\n".join(
        [
            "---COMMIT---",
            "src/c.py",
            "src/a.py",
            "src/b.py",
            "---COMMIT---",
            "src/b.py",
            "src/a.py",
            "src/c.py",
            "---COMMIT---",
            "src/b.py",
            "src/c.py",
        ]
    )
    signals = parse_git_log_name_only(
        log_text,
        {},
        churn_threshold=3,
        cochange_min_count=2,
        max_files_per_commit=3,
    )
    churn_refs = [s.source_ref for s in signals if s.subcategory == "git.churn"]
    cochange_refs = [s.source_ref for s in signals if s.subcategory == "git.cochange"]
    assert churn_refs == ["src/b.py", "src/c.py"]
    assert cochange_refs == [
        "src/b.py <-> src/c.py",  # count=3
        "src/a.py <-> src/b.py",  # count=2
        "src/a.py <-> src/c.py",  # count=2
    ]
    # All churn signals precede all cochange signals
    subcategories = [s.subcategory for s in signals]
    assert subcategories == [
        "git.churn",
        "git.churn",
        "git.cochange",
        "git.cochange",
        "git.cochange",
    ]


def test_log_returns_empty_tuple_when_nothing_meets_thresholds() -> None:
    log_text = "---COMMIT---\nabc1234\nsrc/only_once.py\n"
    signals = parse_git_log_name_only(log_text, {"src/only_once.py": "core"})
    assert signals == ()


# ---------------------------------------------------------------------------
# parse_git_log_name_only: fail-closed ValueError cases
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("bad_log", [None, 42, b"---COMMIT---", []])
def test_log_rejects_non_str_log_text(bad_log: object) -> None:
    with pytest.raises(ValueError):
        parse_git_log_name_only(bad_log, {})  # type: ignore[arg-type]


@pytest.mark.parametrize("bad_scopes", [None, "not-a-dict", {"": "core"}, {"a.py": "bad"}])
def test_log_rejects_invalid_path_scopes(bad_scopes: object) -> None:
    with pytest.raises(ValueError):
        parse_git_log_name_only("", bad_scopes)  # type: ignore[arg-type]


@pytest.mark.parametrize("bad_delim", ["", "   ", "\t\n", None, 123])
def test_log_rejects_invalid_commit_delimiter(bad_delim: object) -> None:
    with pytest.raises(ValueError):
        parse_git_log_name_only("", {}, commit_delimiter=bad_delim)  # type: ignore[arg-type]


@pytest.mark.parametrize("bad_val", [0, -1, True, False, 1.5, "3", None])
def test_log_rejects_invalid_churn_threshold(bad_val: object) -> None:
    with pytest.raises(ValueError):
        parse_git_log_name_only("", {}, churn_threshold=bad_val)  # type: ignore[arg-type]


@pytest.mark.parametrize("bad_val", [0, -2, True, False, 2.0, "2", None])
def test_log_rejects_invalid_cochange_min_count(bad_val: object) -> None:
    with pytest.raises(ValueError):
        parse_git_log_name_only("", {}, cochange_min_count=bad_val)  # type: ignore[arg-type]


@pytest.mark.parametrize("bad_val", [1, 0, -5, True, False, 20.0, "20", None])
def test_log_rejects_invalid_max_files_per_commit(bad_val: object) -> None:
    with pytest.raises(ValueError):
        parse_git_log_name_only("", {}, max_files_per_commit=bad_val)  # type: ignore[arg-type]
