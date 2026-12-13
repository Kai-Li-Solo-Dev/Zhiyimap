"""Pytest grading suite for scope_policy_core."""

from dataclasses import FrozenInstanceError

import pytest

from scope_policy_core import (
    VALID_SCOPES,
    ScopePolicy,
    classify_path,
    normalize_repo_path,
    validate_policy,
)


# ---------------------------------------------------------------------------
# 1. Constants & ScopePolicy contract
# ---------------------------------------------------------------------------


def test_valid_scopes_exact_members_and_type():
    assert isinstance(VALID_SCOPES, frozenset)
    assert VALID_SCOPES == frozenset({"ignored", "core", "tests", "examples", "docs"})


def test_scope_policy_defaults_and_immutability():
    policy = ScopePolicy()
    assert policy.custom_overrides == ()
    assert policy.custom_ignores == ()
    with pytest.raises((FrozenInstanceError, AttributeError)):
        policy.custom_ignores = ("*.tmp",)  # type: ignore[misc]


# ---------------------------------------------------------------------------
# 2. normalize_repo_path — valid inputs
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("src/app.py", "src/app.py"),
        ("README.md", "README.md"),
        (r"src\pkg\mod.py", "src/pkg/mod.py"),
        ("./src/app.py", "src/app.py"),
        ("./././src/app.py", "src/app.py"),
        (r".\src\app.py", "src/app.py"),
        ("src///pkg//app.py", "src/pkg/app.py"),
        ("src/pkg/", "src/pkg"),
        ("src/pkg///", "src/pkg"),
        ("a/./b.py", "a/b.py"),
        ("a/././b/./c.py", "a/b/c.py"),
        (r".\./a//./b\c/", "a/b/c"),
        (".github/workflows/ci.yml", ".github/workflows/ci.yml"),
        ("a/.gitignore", "a/.gitignore"),
        (".env.example", ".env.example"),
        ("a/.../b.py", "a/.../b.py"),
    ],
)
def test_normalize_repo_path_valid(raw, expected):
    assert normalize_repo_path(raw) == expected


# ---------------------------------------------------------------------------
# 3. normalize_repo_path — fail-closed ValueError cases
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad_input",
    [
        None,
        123,
        b"src/app.py",
        ["src/app.py"],
        "",
        " ",
        "   \t\n  ",
        "/",
        "/etc/passwd",
        "//server/share/file.py",
        r"\abs\path.py",
        "C:/Users/dev/file.py",
        r"D:\repo\file.py",
        "c:/a.py",
        "Z:relative_drive.py",
        "..",
        "../a.py",
        "a/../b.py",
        "a/b/..",
        "./../a.py",
        r"a\..\b.py",
        ".",
        "./",
        "./.",
        "././",
        r".\\",
    ],
)
def test_normalize_repo_path_invalid_raises_value_error(bad_input):
    with pytest.raises(ValueError):
        normalize_repo_path(bad_input)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# 4. validate_policy — valid and fail-closed ValueError cases
# ---------------------------------------------------------------------------


def test_validate_policy_valid():
    validate_policy(ScopePolicy())
    validate_policy(
        ScopePolicy(
            custom_overrides=(
                ("vendor/**", "ignored"),
                ("src/**", "core"),
                ("qa/**", "tests"),
                ("demos/**", "examples"),
                ("guides/**", "docs"),
            ),
            custom_ignores=("*.log", "tmp/**"),
        )
    )


@pytest.mark.parametrize(
    "bad_policy",
    [
        ScopePolicy(custom_overrides=(("", "core"),)),
        ScopePolicy(custom_overrides=(("   ", "docs"),)),
        ScopePolicy(custom_overrides=(("*.py", "invalid_scope"),)),
        ScopePolicy(custom_overrides=(("*.py", ""),)),
        ScopePolicy(custom_overrides=(("*.py", "CORE"),)),
        ScopePolicy(custom_ignores=("",)),
        ScopePolicy(custom_ignores=(" \t\n ",)),
        ScopePolicy(custom_ignores=("*.log", "   ")),
    ],
)
def test_validate_policy_invalid_entries_raise_value_error(bad_policy):
    with pytest.raises(ValueError):
        validate_policy(bad_policy)


# ---------------------------------------------------------------------------
# 5. Outer precedence: custom_overrides > custom_ignores > default_ignore > default_scope
# ---------------------------------------------------------------------------


def test_custom_overrides_beats_custom_ignores_and_default_ignore():
    policy = ScopePolicy(
        custom_overrides=(
            ("dist/keep.py", "core"),
            ("README.md", "core"),
        ),
        custom_ignores=("dist/**", "*.md"),
    )
    assert classify_path("dist/keep.py", policy) == "core"
    assert classify_path("dist/drop.py", policy) == "ignored"
    assert classify_path("README.md", policy) == "core"
    assert classify_path("CHANGELOG.md", policy) == "ignored"


def test_custom_overrides_first_match_wins():
    policy = ScopePolicy(
        custom_overrides=(
            ("src/special/**", "docs"),
            ("src/**", "tests"),
        ),
    )
    assert classify_path("src/special/guide.py", policy) == "docs"
    assert classify_path("src/other/app.py", policy) == "tests"


def test_custom_ignores_beats_default_scope():
    policy = ScopePolicy(custom_ignores=("src/generated/**", "docs/drafts/*.md"))
    assert classify_path("src/generated/proto.py", policy) == "ignored"
    assert classify_path("docs/drafts/wip.md", policy) == "ignored"
    assert classify_path("docs/final.md", policy) == "docs"


@pytest.mark.parametrize(
    "segment",
    [
        ".git",
        "__pycache__",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        ".hypothesis",
        "node_modules",
        "target",
        "dist",
        "build",
        ".venv",
        "venv",
        ".tox",
        ".intake",
    ],
)
def test_default_ignore_all_segments_root_and_nested(segment):
    assert classify_path(f"{segment}/file.py") == "ignored"
    assert classify_path(f"tests/{segment}/test_foo.py") == "ignored"
    assert classify_path(f"docs/{segment}/README.md") == "ignored"


@pytest.mark.parametrize(
    "path",
    [
        ".hypothesis/examples/abc123",
        ".hypothesis/examples/subdir/example.bin",
        "pkg/.hypothesis/foo",
        "pkg/sub/.hypothesis/constants/bar.json",
    ],
)
def test_default_ignore_hypothesis_cache_paths(path):
    assert classify_path(path) == "ignored"


# ---------------------------------------------------------------------------
# 6. default_scope strict top-down rules & overlap cases
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        # Required overlap cases
        ("tests/fixtures/a.py", "tests"),
        ("examples/test_foo.py", "examples"),
        ("docs/harness-map.md", "core"),
        ("AGENTS.md", "core"),
        ("README.md", "docs"),
        ("LICENSE", "docs"),
        # Rule 1: examples (case-insensitive segments)
        ("examples/quickstart.py", "examples"),
        ("Example/demo.py", "examples"),
        ("BENCHMARKS/perf.py", "examples"),
        ("pkg/benchmark/run.py", "examples"),
        ("samples/hello.py", "examples"),
        ("examples/tests/test_demo.py", "examples"),
        # Rule 2: tests (case-insensitive segments & filenames)
        ("tests/unit/test_core.py", "tests"),
        ("Tests/helper.py", "tests"),
        ("test/integration.py", "tests"),
        ("pkg/Test/data.json", "tests"),
        ("src/test_parser.py", "tests"),
        ("src/parser_test.py", "tests"),
        ("src/conftest.py", "tests"),
        ("src/TEST_UPPER.PY", "tests"),
        ("src/CONFTEST.PY", "tests"),
        # Rule 3: standalone fixtures -> examples (after tests)
        ("fixtures/sample.json", "examples"),
        ("pkg/Fixtures/data.py", "examples"),
        ("test/fixtures/b.py", "tests"),
        # Rule 4: core architecture spec exceptions (before docs)
        ("structure_map.md", "core"),
        ("units/a.md", "core"),
        ("units/scope_policy_core/spec.md", "core"),
        ("specs/overview.md", "core"),
        ("specs/v2/design.md", "core"),
        ("docs/api-spec.md", "core"),
        ("docs/SPEC.md", "core"),
        ("docs/MySpec_v2.md", "core"),
        # Rule 5: docs & licenses (excluding constraint rule files)
        ("docs/guide.md", "docs"),
        ("docs/architecture/overview.md", "docs"),
        ("docs/structure_map.md", "docs"),
        ("CHANGELOG.md", "docs"),
        ("LICENSE.txt", "docs"),
        ("license-mit.md", "docs"),
        ("NOTICE", "docs"),
        ("NOTICE.txt", "docs"),
        ("COMMERCIAL-LICENSE.md", "docs"),
        ("commercial-license.md", "docs"),
        # Constraint rule files excluded from docs -> fall through to core
        ("CLAUDE.md", "core"),
        ("CONTRIBUTING.md", "core"),
        ("SKILL.md", "core"),
        ("docs/AGENTS.md", "core"),
        # Rule 6: core catch-all fallback
        ("src/main.py", "core"),
        ("pyproject.toml", "core"),
        ("Cargo.toml", "core"),
        ("Dockerfile", "core"),
        ("Dockerfile.prod", "core"),
        (".env.example", "core"),
        (".github/workflows/ci.yml", "core"),
        ("Makefile", "core"),
        ("scripts/release.sh", "core"),
        ("pkg/README.md", "core"),
        ("src/LICENSE", "core"),
        ("docs/diagram.png", "core"),
        ("src/testing.py", "core"),
        ("src/my_conftest.py", "core"),
    ],
)
def test_default_scope_classification(path, expected):
    assert classify_path(path) == expected


# ---------------------------------------------------------------------------
# 7. POSIX glob matching: ** zero-segment & single-segment * boundaries
# ---------------------------------------------------------------------------


def test_glob_double_star_zero_and_multi_segments():
    policy = ScopePolicy(
        custom_overrides=(
            ("pkg/**/*.txt", "docs"),
            ("**/*.sql", "examples"),
            ("archive/**", "ignored"),
        )
    )
    # Zero segments for **
    assert classify_path("pkg/a.txt", policy) == "docs"
    assert classify_path("query.sql", policy) == "examples"
    # Single and multiple segments for **
    assert classify_path("pkg/sub/a.txt", policy) == "docs"
    assert classify_path("pkg/a/b/c/d.txt", policy) == "docs"
    assert classify_path("db/migrations/001.sql", policy) == "examples"
    assert classify_path("archive/a.py", policy) == "ignored"
    assert classify_path("archive/2026/q4/a.py", policy) == "ignored"
    # Non-matches
    assert classify_path("other/a.txt", policy) == "core"
    assert classify_path("pkg/a.py", policy) == "core"


def test_glob_single_star_does_not_cross_slash():
    policy = ScopePolicy(
        custom_overrides=(
            ("docs/*.txt", "examples"),
            ("*.toml", "docs"),
            ("src/*/main.py", "tests"),
        )
    )
    # Direct single-segment matches
    assert classify_path("docs/notes.txt", policy) == "examples"
    assert classify_path("pyproject.toml", policy) == "docs"
    assert classify_path("src/app/main.py", policy) == "tests"
    # Must NOT cross directory boundaries
    assert classify_path("docs/sub/notes.txt", policy) == "core"
    assert classify_path("pkg/pyproject.toml", policy) == "core"
    assert classify_path("src/a/b/main.py", policy) == "core"
    assert classify_path("src/main.py", policy) == "core"


def test_classify_path_normalizes_before_matching():
    policy = ScopePolicy(custom_overrides=(("src/gen/*.py", "ignored"),))
    assert classify_path(r".\src\.\gen//out.py", policy) == "ignored"
    assert classify_path(r".\units\a.md") == "core"
    assert classify_path("././tests//fixtures/./a.py") == "tests"


# ---------------------------------------------------------------------------
# 8. classify_path fail-closed error propagation
# ---------------------------------------------------------------------------


def test_classify_path_invalid_path_raises_value_error():
    with pytest.raises(ValueError):
        classify_path("../escape.py")
    with pytest.raises(ValueError):
        classify_path("/abs/path.py", ScopePolicy())
    with pytest.raises(ValueError):
        classify_path("", None)


def test_classify_path_invalid_policy_raises_value_error():
    bad = ScopePolicy(custom_overrides=(("*.py", "not_a_scope"),))
    with pytest.raises(ValueError):
        classify_path("src/app.py", bad)
