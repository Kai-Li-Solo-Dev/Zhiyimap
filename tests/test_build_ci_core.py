"""Grading test suite for Unit 5: build_ci_core (v2.0)."""

from __future__ import annotations

from dataclasses import FrozenInstanceError, fields
import pytest

from build_ci_core import (
    ALLOWED_SCOPES,
    KNOWN_CI_TOOLS,
    RawSignal,
    detect_manifest_ci_drift,
    parse_cargo_toml,
    parse_github_workflow,
    parse_pyproject_toml,
)


# ---------------------------------------------------------------------------
# Constants & RawSignal contract
# ---------------------------------------------------------------------------


def test_constants_exact_values() -> None:
    assert ALLOWED_SCOPES == frozenset({"core", "tests", "examples", "docs"})
    assert "ignored" not in ALLOWED_SCOPES
    assert KNOWN_CI_TOOLS == (
        "pytest",
        "ruff",
        "mypy",
        "flake8",
        "unittest",
        "cargo test",
        "zhiyi verify",
    )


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
        category="build_ci",
        subcategory="build_ci.dependencies",
        scope="core",
        status="verified",
        source_ref="pyproject.toml",
        summary="Python manifest",
        join_keys=("pyproject.toml",),
        raw_fingerprint_input="build_ci.dependencies|core|pyproject.toml",
        data={"ecosystem": "python"},
    )
    with pytest.raises(FrozenInstanceError):
        sig.status = "gap"  # type: ignore[misc]


# ---------------------------------------------------------------------------
# parse_pyproject_toml
# ---------------------------------------------------------------------------


def test_parse_pyproject_toml_full_with_cli_module_map() -> None:
    content = """
[project]
name = "zhiyi"
dependencies = ["pydantic>=2.0", "click==8.1.7"]

[project.optional-dependencies]
dev = ["pytest>=8.0", "ruff>=0.6.0"]
lint = ["mypy[reports]>=1.10"]

[project.scripts]
zhiyi = "zhiyi.cli.main:main"
zhiyi-check = "zhiyi.cli.check"
empty_target = ""
missing_mod = ":main"
"""
    signals = parse_pyproject_toml("pyproject.toml", "core", content)
    assert isinstance(signals, tuple)
    assert len(signals) == 1
    sig = signals[0]
    assert sig.category == "build_ci"
    assert sig.subcategory == "build_ci.dependencies"
    assert sig.scope == "core"
    assert sig.status == "verified"
    assert sig.source_ref == "pyproject.toml"
    assert sig.summary
    assert "pyproject.toml" in sig.join_keys
    assert sig.raw_fingerprint_input
    assert sig.data["ecosystem"] == "python"
    assert sig.data["name"] == "zhiyi"
    assert sig.data["dependencies"] == ["pydantic>=2.0", "click==8.1.7"]
    assert sig.data["optional_groups"] == ["dev", "lint"]
    assert sig.data["optional_dependencies"] == [
        "pytest>=8.0",
        "ruff>=0.6.0",
        "mypy[reports]>=1.10",
    ]
    assert sig.data["scripts"] == {
        "zhiyi": "zhiyi.cli.main:main",
        "zhiyi-check": "zhiyi.cli.check",
        "empty_target": "",
        "missing_mod": ":main",
    }
    assert sig.data["cli_module_map"] == {
        "zhiyi": "zhiyi.cli.main",
        "zhiyi-check": "zhiyi.cli.check",
    }


def test_parse_pyproject_toml_dependency_groups_extraction_and_normalization() -> None:
    content = """
[project]
name = "zhiyi"
dependencies = ["pydantic>=2.0"]

[project.optional-dependencies]
docs = ["mkdocs>=1.6"]

[dependency-groups]
test = ["pytest[cov]==8.2.0", "My_Pkg.Name~=1.0"]
dev = ["Ruff>=0.6.0; python_version >= '3.11'"]
lint = ["mypy[reports]>=1.10"]
"""
    signals = parse_pyproject_toml("pyproject.toml", "core", content)
    assert len(signals) == 1
    sig = signals[0]
    assert sig.status == "verified"
    assert sig.data["dependencies"] == ["pydantic>=2.0"]
    assert sig.data["optional_groups"] == ["docs"]
    assert sig.data["optional_dependencies"] == [
        "mkdocs>=1.6",
        "ruff",
        "mypy",
        "pytest",
        "my-pkg-name",
    ]


def test_parse_pyproject_toml_dependency_groups_skips_include_group_and_non_strings() -> None:
    content = """
[project]
name = "zhiyi"

[dependency-groups]
lint = ["ruff>=0.6.0"]
dev = [
    { include-group = "lint" },
    "pytest>=8.0",
    "",
    "   ",
    123,
    true,
]
malformed = "not-a-list"
"""
    signals = parse_pyproject_toml("pyproject.toml", "core", content)
    assert len(signals) == 1
    sig = signals[0]
    assert sig.status == "verified"
    assert sig.data["optional_groups"] == []
    assert sig.data["optional_dependencies"] == ["pytest", "ruff"]


def test_parse_pyproject_toml_empty_valid_toml() -> None:
    signals = parse_pyproject_toml("sub/pyproject.toml", "examples", "")
    assert len(signals) == 1
    sig = signals[0]
    assert sig.subcategory == "build_ci.dependencies"
    assert sig.status == "verified"
    assert sig.scope == "examples"
    assert sig.data == {
        "ecosystem": "python",
        "name": "",
        "dependencies": [],
        "optional_groups": [],
        "optional_dependencies": [],
        "scripts": {},
        "cli_module_map": {},
    }


def test_parse_pyproject_toml_malformed_returns_unknown() -> None:
    signals = parse_pyproject_toml("pyproject.toml", "core", "[project\nname = 'broken'")
    assert len(signals) == 1
    sig = signals[0]
    assert sig.category == "build_ci"
    assert sig.subcategory == "build_ci.unknowns"
    assert sig.scope == "core"
    assert sig.status == "unknown"
    assert sig.source_ref == "pyproject.toml"
    assert sig.data["reason"] == "invalid_toml"
    assert isinstance(sig.data["error"], str) and sig.data["error"]


@pytest.mark.parametrize(
    "bad_path",
    [
        "",
        "   ",
        " pyproject.toml",
        "pyproject.toml ",
        "/pyproject.toml",
        "pyproject.toml/",
        "sub\\pyproject.toml",
        "../pyproject.toml",
        "a/../pyproject.toml",
        "a//pyproject.toml",
        123,
    ],
)
def test_parse_pyproject_toml_invalid_rel_path_raises(bad_path: object) -> None:
    with pytest.raises(ValueError):
        parse_pyproject_toml(bad_path, "core", "")  # type: ignore[arg-type]


@pytest.mark.parametrize("bad_scope", ["ignored", "", "CORE", "unknown", None])
def test_parse_pyproject_toml_invalid_scope_raises(bad_scope: object) -> None:
    with pytest.raises(ValueError):
        parse_pyproject_toml("pyproject.toml", bad_scope, "")  # type: ignore[arg-type]


@pytest.mark.parametrize("bad_content", [None, b"[project]", 42, ["a"]])
def test_parse_pyproject_toml_non_str_content_raises(bad_content: object) -> None:
    with pytest.raises(ValueError):
        parse_pyproject_toml("pyproject.toml", "core", bad_content)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# parse_cargo_toml
# ---------------------------------------------------------------------------


def test_parse_cargo_toml_full() -> None:
    content = """
[package]
name = "zunftlink"
version = "0.1.0"

[dependencies]
serde = "1.0"
clap = { version = "4.5", features = ["derive"] }

[dev-dependencies]
tempfile = "3.10"
assert_cmd = "2.0"

[[bin]]
name = "zunftlink-cli"
path = "src/main.rs"

[[bin]]
name = "a-helper"
path = "src/helper.rs"
"""
    signals = parse_cargo_toml("Cargo.toml", "core", content)
    assert isinstance(signals, tuple)
    assert len(signals) == 1
    sig = signals[0]
    assert sig.category == "build_ci"
    assert sig.subcategory == "build_ci.dependencies"
    assert sig.scope == "core"
    assert sig.status == "verified"
    assert sig.source_ref == "Cargo.toml"
    assert sig.data == {
        "ecosystem": "rust",
        "name": "zunftlink",
        "dependencies": ["clap", "serde"],
        "dev_dependencies": ["assert_cmd", "tempfile"],
        "bins": ["a-helper", "zunftlink-cli"],
    }


def test_parse_cargo_toml_minimal() -> None:
    signals = parse_cargo_toml("crates/lib/Cargo.toml", "docs", "[package]\nname = 'mini'\n")
    assert len(signals) == 1
    sig = signals[0]
    assert sig.status == "verified"
    assert sig.data == {
        "ecosystem": "rust",
        "name": "mini",
        "dependencies": [],
        "dev_dependencies": [],
        "bins": [],
    }


def test_parse_cargo_toml_malformed_returns_unknown() -> None:
    signals = parse_cargo_toml("Cargo.toml", "core", "[package]\nname = \n")
    assert len(signals) == 1
    sig = signals[0]
    assert sig.subcategory == "build_ci.unknowns"
    assert sig.status == "unknown"
    assert sig.data["reason"] == "invalid_toml"
    assert isinstance(sig.data["error"], str) and sig.data["error"]


def test_parse_cargo_toml_fail_closed_value_errors() -> None:
    with pytest.raises(ValueError):
        parse_cargo_toml("../Cargo.toml", "core", "")
    with pytest.raises(ValueError):
        parse_cargo_toml("Cargo.toml", "ignored", "")
    with pytest.raises(ValueError):
        parse_cargo_toml("Cargo.toml", "core", None)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# parse_github_workflow
# ---------------------------------------------------------------------------


def test_parse_github_workflow_single_and_multiline_run_steps() -> None:
    wf = """name: CI
on: [push, pull_request]
jobs:
  verify:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - name: Lint
        run: ruff check . # inline comment
      - run: "mypy src"
      - name: Test Suite
        run: |
          # shell comment with flake8 should be ignored
          pytest -q tests/

          python -m unittest discover
        shell: bash
      - name: Rust and Zhiyi
        run: >-
          cargo test --workspace
          zhiyi verify --strict
        if: always()
"""
    signals = parse_github_workflow(".github/workflows/ci.yml", "core", wf)
    assert isinstance(signals, tuple)
    assert len(signals) == 1
    sig = signals[0]
    assert sig.category == "build_ci"
    assert sig.subcategory == "build_ci.workflows"
    assert sig.scope == "core"
    assert sig.status == "verified"
    assert sig.source_ref == ".github/workflows/ci.yml"
    assert sig.data["run_steps"] == [
        "ruff check .",
        "mypy src",
        "pytest -q tests/",
        "python -m unittest discover",
        "cargo test --workspace",
        "zhiyi verify --strict",
    ]
    assert sig.data["tools"] == [
        "cargo test",
        "mypy",
        "pytest",
        "ruff",
        "unittest",
        "zhiyi verify",
    ]


def test_parse_github_workflow_whole_token_matching_no_false_positives() -> None:
    wf = """name: FalsePositiveCheck
jobs:
  check:
    runs-on: ubuntu-latest
    steps:
      - run: |
          pip install flake8-bugbear
          echo mypytest pytest_helper ruffle unittests
          cargo testing
          .venv/bin/flake8 src/
"""
    signals = parse_github_workflow(".github/workflows/lint.yml", "tests", wf)
    assert len(signals) == 1
    sig = signals[0]
    assert sig.status == "verified"
    assert sig.data["tools"] == ["flake8"]


@pytest.mark.parametrize(
    ("bad_wf", "expected_detail"),
    [
        ("", "empty_workflow"),
        ("   \n  \n", "empty_workflow"),
        ("name: CI\njobs:\n\tbuild:\n\t\truns-on: ubuntu-latest\n", "tab_indentation"),
        ("name: CI\non: push\nsteps:\n  - run: pytest\n", "missing_jobs"),
    ],
)
def test_parse_github_workflow_invalid_returns_unknown(
    bad_wf: str, expected_detail: str
) -> None:
    signals = parse_github_workflow(".github/workflows/bad.yml", "core", bad_wf)
    assert len(signals) == 1
    sig = signals[0]
    assert sig.category == "build_ci"
    assert sig.subcategory == "build_ci.unknowns"
    assert sig.scope == "core"
    assert sig.status == "unknown"
    assert sig.data["reason"] == "invalid_workflow"
    assert sig.data["detail"] == expected_detail


def test_parse_github_workflow_fail_closed_value_errors() -> None:
    with pytest.raises(ValueError):
        parse_github_workflow("/.github/workflows/ci.yml", "core", "jobs:\n")
    with pytest.raises(ValueError):
        parse_github_workflow(".github/workflows/ci.yml", "ignored", "jobs:\n")
    with pytest.raises(ValueError):
        parse_github_workflow(".github/workflows/ci.yml", "core", 123)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# detect_manifest_ci_drift
# ---------------------------------------------------------------------------


def test_detect_manifest_ci_drift_aligned_returns_empty() -> None:
    dep = parse_pyproject_toml(
        "pyproject.toml",
        "core",
        """
[project]
name = "demo"
dependencies = ["Ruff>=0.6.0; python_version >= '3.11'"]

[project.optional-dependencies]
dev = ["pytest==8.2.0", "mypy[reports]>=1.10"]
""",
    )
    wf = parse_github_workflow(
        ".github/workflows/ci.yml",
        "core",
        """
jobs:
  ci:
    runs-on: ubuntu-latest
    steps:
      - run: |
          ruff check .
          mypy src
          pytest -q
""",
    )
    assert detect_manifest_ci_drift(dep, wf) == ()


def test_detect_manifest_ci_drift_zero_drift_with_dependency_groups() -> None:
    dep = parse_pyproject_toml(
        "pyproject.toml",
        "core",
        """
[project]
name = "demo"
dependencies = ["pydantic>=2.0"]

[dependency-groups]
lint = ["Ruff>=0.6.0"]
dev = [
    { include-group = "lint" },
    "pytest>=8.0",
]
""",
    )
    wf = parse_github_workflow(
        ".github/workflows/ci.yml",
        "core",
        """
jobs:
  ci:
    runs-on: ubuntu-latest
    steps:
      - run: |
          ruff check .
          pytest -q
""",
    )
    assert detect_manifest_ci_drift(dep, wf) == ()


def test_detect_manifest_ci_drift_undeclared_tools_and_aggregation() -> None:
    dep = parse_pyproject_toml(
        "pyproject.toml",
        "core",
        """
[project]
name = "demo"
dependencies = ["pytest>=8.0"]
""",
    )
    wf1 = parse_github_workflow(
        ".github/workflows/b_lint.yml",
        "core",
        "jobs:\n  lint:\n    steps:\n      - run: ruff check .\n      - run: mypy src\n",
    )
    wf2 = parse_github_workflow(
        ".github/workflows/a_test.yml",
        "core",
        "jobs:\n  test:\n    steps:\n      - run: ruff check .\n      - run: pytest\n",
    )
    drift = detect_manifest_ci_drift(dep, wf1 + wf2)
    assert len(drift) == 2

    mypy_sig, ruff_sig = drift
    assert mypy_sig.subcategory == "build_ci.drift"
    assert mypy_sig.scope == "core"
    assert mypy_sig.status == "gap"
    assert mypy_sig.data == {
        "kind": "undeclared_ci_tool",
        "tool": "mypy",
        "workflows": [".github/workflows/b_lint.yml"],
    }

    assert ruff_sig.subcategory == "build_ci.drift"
    assert ruff_sig.scope == "core"
    assert ruff_sig.status == "gap"
    assert ruff_sig.data == {
        "kind": "undeclared_ci_tool",
        "tool": "ruff",
        "workflows": [
            ".github/workflows/a_test.yml",
            ".github/workflows/b_lint.yml",
        ],
    }


def test_detect_manifest_ci_drift_no_ci_test_step() -> None:
    dep = parse_pyproject_toml(
        "pyproject.toml",
        "core",
        """
[project]
name = "demo"
dependencies = ["ruff>=0.6.0"]
""",
    )
    wf = parse_github_workflow(
        ".github/workflows/lint.yml",
        "core",
        "jobs:\n  lint:\n    steps:\n      - run: ruff check .\n",
    )
    drift = detect_manifest_ci_drift(dep, wf)
    assert len(drift) == 1
    sig = drift[0]
    assert sig.subcategory == "build_ci.drift"
    assert sig.scope == "core"
    assert sig.status == "gap"
    assert sig.source_ref == "pyproject.toml"
    assert sig.data == {
        "kind": "no_ci_test_step",
        "manifest": "pyproject.toml",
    }


@pytest.mark.parametrize("test_cmd", ["python -m unittest discover", "zhiyi verify"])
def test_detect_manifest_ci_drift_unittest_or_zhiyi_verify_satisfies_test_step(
    test_cmd: str,
) -> None:
    dep = parse_pyproject_toml(
        "pyproject.toml",
        "core",
        "[project]\nname = 'demo'\ndependencies = []\n",
    )
    wf = parse_github_workflow(
        ".github/workflows/ci.yml",
        "core",
        f"jobs:\n  test:\n    steps:\n      - run: {test_cmd}\n",
    )
    assert detect_manifest_ci_drift(dep, wf) == ()


def test_detect_manifest_ci_drift_ignores_non_core_and_rust_and_unknowns() -> None:
    non_core_py = parse_pyproject_toml(
        "examples/pyproject.toml", "examples", "[project]\nname = 'ex'\n"
    )
    core_rust = parse_cargo_toml("Cargo.toml", "core", "[package]\nname = 'rs'\n")
    unknown_dep = parse_pyproject_toml("bad/pyproject.toml", "core", "[broken")
    non_core_wf = parse_github_workflow(
        ".github/workflows/docs.yml",
        "docs",
        "jobs:\n  docs:\n    steps:\n      - run: flake8 docs/\n",
    )
    unknown_wf = parse_github_workflow(".github/workflows/empty.yml", "core", "")

    drift = detect_manifest_ci_drift(
        non_core_py + core_rust + unknown_dep,
        non_core_wf + unknown_wf,
    )
    assert drift == ()


def test_detect_manifest_ci_drift_fail_closed_value_errors() -> None:
    valid_dep = parse_pyproject_toml("pyproject.toml", "core", "[project]\nname = 'a'\n")
    valid_wf = parse_github_workflow(
        ".github/workflows/ci.yml",
        "core",
        "jobs:\n  t:\n    steps:\n      - run: pytest\n",
    )
    with pytest.raises(ValueError):
        detect_manifest_ci_drift(list(valid_dep), valid_wf)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        detect_manifest_ci_drift(valid_dep, list(valid_wf))  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        detect_manifest_ci_drift(("not-a-signal",), valid_wf)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        detect_manifest_ci_drift(valid_dep, (None,))  # type: ignore[arg-type]
