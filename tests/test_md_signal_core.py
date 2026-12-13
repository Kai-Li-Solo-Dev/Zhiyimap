"""Grading test suite for md_signal_core."""

from dataclasses import FrozenInstanceError, fields
import pytest

from md_signal_core import (
    ALLOWED_SCOPES,
    EXCLUDED_CONSTRAINT_FILES,
    RawSignal,
    extract_inline_code_symbols,
    extract_markdown_signals,
    resolve_relative_posix_link,
)


# ---------------------------------------------------------------------------
# Constants & RawSignal Contract
# ---------------------------------------------------------------------------


def test_constants_exact_values() -> None:
    assert ALLOWED_SCOPES == frozenset({"core", "tests", "examples", "docs"})
    assert "ignored" not in ALLOWED_SCOPES
    assert EXCLUDED_CONSTRAINT_FILES == frozenset(
        {"AGENTS.md", "CLAUDE.md", "CONTRIBUTING.md", "SKILL.md"}
    )


def test_raw_signal_is_frozen_dataclass_with_expected_fields() -> None:
    sig = RawSignal(
        category="docs",
        subcategory="docs.pages",
        scope="docs",
        status="verified",
        source_ref="docs/readme.md",
        summary="summary",
        join_keys=("docs/readme.md",),
        raw_fingerprint_input="docs.pages|docs/readme.md|1|",
        data={"lines": 1, "headings": []},
    )
    field_names = {f.name for f in fields(RawSignal)}
    assert field_names == {
        "category",
        "subcategory",
        "scope",
        "status",
        "source_ref",
        "summary",
        "join_keys",
        "raw_fingerprint_input",
        "data",
    }
    assert "fact_id" not in field_names
    assert "fingerprint" not in field_names
    with pytest.raises(FrozenInstanceError):
        sig.status = "conflict"  # type: ignore[misc]


# ---------------------------------------------------------------------------
# resolve_relative_posix_link
# ---------------------------------------------------------------------------


def test_resolve_simple_relative_and_dot_segments() -> None:
    assert resolve_relative_posix_link("docs/guide.md", "intro.md") == "docs/intro.md"
    assert resolve_relative_posix_link("docs/guide.md", "./sub/intro.md") == "docs/sub/intro.md"
    assert resolve_relative_posix_link("README.md", "docs/guide.md") == "docs/guide.md"


def test_resolve_parent_traversal_inside_repo() -> None:
    assert resolve_relative_posix_link("docs/arch/spec.md", "../guide.md") == "docs/guide.md"
    assert resolve_relative_posix_link("docs/arch/spec.md", "../../README.md") == "README.md"
    assert (
        resolve_relative_posix_link("a/b/c/doc.md", "../../d/../e/file.py")
        == "a/e/file.py"
    )


def test_resolve_parent_traversal_escapes_repo_root() -> None:
    assert resolve_relative_posix_link("docs/arch/spec.md", "../../../outside.md") == ""
    assert resolve_relative_posix_link("README.md", "../outside.md") == ""
    assert resolve_relative_posix_link("docs/spec.md", "../../") == ""


def test_resolve_absolute_path_returns_empty_sentinel() -> None:
    assert resolve_relative_posix_link("docs/spec.md", "/README.md") == ""
    assert resolve_relative_posix_link("docs/spec.md", "/etc/passwd") == ""


def test_resolve_strips_anchor_query_whitespace_and_angle_brackets() -> None:
    assert (
        resolve_relative_posix_link("docs/spec.md", "  <./sub/api.md?raw=1#overview>  ")
        == "docs/sub/api.md"
    )
    assert (
        resolve_relative_posix_link("docs/spec.md", "../src/main.py#L42")
        == "src/main.py"
    )


@pytest.mark.parametrize(
    "raw_target",
    [
        "",
        "   ",
        "#section-1",
        "  #top  ",
        "http://example.com/page",
        "https://example.com/docs#anchor",
        "HTTPS://EXAMPLE.COM/UPPER",
        "mailto:team@example.com",
        "data:text/plain;base64,SGVsbG8=",
        "tel:+1-555-0100",
    ],
)
def test_resolve_ignores_empty_anchors_and_uri_schemes(raw_target: str) -> None:
    assert resolve_relative_posix_link("docs/spec.md", raw_target) is None


def test_resolve_directory_link_strips_trailing_slash() -> None:
    assert resolve_relative_posix_link("README.md", "benchmarks/") == "benchmarks"
    assert (
        resolve_relative_posix_link("docs/spec.md", "../benchmarks/#results")
        == "benchmarks"
    )


def test_resolve_normalizes_backslashes() -> None:
    assert (
        resolve_relative_posix_link("docs\\arch\\spec.md", "..\\..\\src\\core.py")
        == "src/core.py"
    )


@pytest.mark.parametrize(
    ("source_rel_path", "raw_target"),
    [
        ("", "a.md"),
        ("   ", "a.md"),
        (None, "a.md"),
        (123, "a.md"),
        ("docs/a.md", None),
        ("docs/a.md", 42),
    ],
)
def test_resolve_invalid_inputs_raise_value_error(
    source_rel_path: object, raw_target: object
) -> None:
    with pytest.raises(ValueError):
        resolve_relative_posix_link(source_rel_path, raw_target)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# extract_inline_code_symbols
# ---------------------------------------------------------------------------


def test_extract_single_and_multi_backtick_symbols_preserves_order() -> None:
    line = (
        "Uses `reconcile_core`, ``ScopePolicy``, `zhiyi/cli/main.py`, "
        "`scope_policy_core.classify_path`, and `reconcile_core` again."
    )
    assert extract_inline_code_symbols(line) == (
        "reconcile_core",
        "ScopePolicy",
        "zhiyi/cli/main.py",
        "scope_policy_core.classify_path",
        "reconcile_core",
    )


def test_extract_filters_whitespace_length_and_invalid_tokens() -> None:
    long_tok = "a" * 81
    max_tok = "b" * 80
    line = (
        f"Skip `x`, `foo bar`, `123abc`, `a@b`, `{long_tok}`, ` leading`, "
        f"keep `ok`, `{max_tok}`, `_priv_fn`, `mod:func-1`."
    )
    assert extract_inline_code_symbols(line) == ("ok", max_tok, "_priv_fn", "mod:func-1")


def test_extract_excludes_http_and_https_urls() -> None:
    line = "Links `http://example.com/a` and `https://example.com/b` vs `api/v1/users`."
    assert extract_inline_code_symbols(line) == ("api/v1/users",)


def test_extract_handles_unclosed_backticks_gracefully() -> None:
    line = "Unclosed ``backticks before `valid_sym` end"
    assert extract_inline_code_symbols(line) == ("valid_sym",)


def test_extract_non_str_raises_value_error() -> None:
    with pytest.raises(ValueError):
        extract_inline_code_symbols(None)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# extract_markdown_signals: Scope -> Category & Summary
# ---------------------------------------------------------------------------


def test_scope_core_routes_to_arch_specs_and_maps() -> None:
    md = "# Core Architecture\nSee `reconcile_core` and [missing](nope.md).\nTODO: finalize\n"
    signals = extract_markdown_signals("specs/core.md", "core", md, frozenset())

    assert all(s.category == "arch_specs" for s in signals)
    assert all(s.scope == "core" for s in signals)

    subcats = [s.subcategory for s in signals]
    assert subcats == [
        "arch_specs.maps",
        "arch_specs.broken_links",
        "arch_specs.open_gaps",
        "arch_specs.symbols",
    ]
    summary_sig = signals[0]
    assert summary_sig.status == "verified"
    assert summary_sig.source_ref == "specs/core.md"
    assert summary_sig.join_keys == ("specs/core.md",)
    assert summary_sig.data == {"lines": 3, "headings": ["Core Architecture"]}


@pytest.mark.parametrize("scope", ["docs", "tests", "examples"])
def test_non_core_scopes_route_to_docs_and_pages(scope: str) -> None:
    md = "# Guide\nUses `demo_fn`.\n"
    signals = extract_markdown_signals(f"{scope}/guide.md", scope, md, set())

    assert all(s.category == "docs" for s in signals)
    assert all(s.scope == scope for s in signals)
    assert [s.subcategory for s in signals] == ["docs.pages", "docs.symbols"]


def test_headings_levels_trailing_hashes_and_cap_12() -> None:
    lines = [f"## Heading {i} ##" for i in range(1, 15)]
    lines.insert(0, "# Top Title #")
    lines.insert(1, "#### Level Four Ignored")
    lines.insert(2, "#not-a-heading")
    md = "\n".join(lines) + "\n"

    signals = extract_markdown_signals("docs/long.md", "docs", md, frozenset())
    assert len(signals) == 1
    headings = signals[0].data["headings"]
    assert isinstance(headings, list)
    assert len(headings) == 12
    assert headings[0] == "Top Title"
    assert headings[1] == "Heading 1"
    assert headings[-1] == "Heading 11"
    assert signals[0].data["lines"] == len(lines)


def test_empty_content_emits_only_summary_signal() -> None:
    signals = extract_markdown_signals("docs/empty.md", "docs", "", frozenset())
    assert len(signals) == 1
    assert signals[0].subcategory == "docs.pages"
    assert signals[0].status == "verified"
    assert signals[0].data == {"lines": 0, "headings": []}


# ---------------------------------------------------------------------------
# extract_markdown_signals: Inline Code Stripping & Symbols
# ---------------------------------------------------------------------------


def test_inline_code_stripping_prevents_link_and_gap_false_positives() -> None:
    md = (
        "Example syntax: `[label](missing.md)` and ``[bad](../escape.md)``.\n"
        "Marker docs mention `TODO`, ``FIXME``, and `KNOWN GAP` as examples.\n"
        "Real link after code `ok_sym` -> [broken](gone.md)\n"
    )
    signals = extract_markdown_signals("docs/syntax.md", "docs", md, frozenset())

    broken = [s for s in signals if s.subcategory == "docs.broken_links"]
    gaps = [s for s in signals if s.subcategory == "docs.open_gaps"]
    symbols = [s for s in signals if s.subcategory == "docs.symbols"]

    assert len(broken) == 1
    assert broken[0].source_ref == "docs/syntax.md:3"
    assert broken[0].data["resolved"] == "docs/gone.md"
    assert gaps == []
    assert len(symbols) == 1
    assert "ok_sym" in symbols[0].data["symbols"]
    assert "TODO" in symbols[0].data["symbols"]


def test_inline_code_stripping_does_not_fuse_adjacent_words() -> None:
    md = "No false gap here: TO`mid_sym`DO should not match.\n"
    signals = extract_markdown_signals("docs/fuse.md", "docs", md, frozenset())
    assert [s for s in signals if s.subcategory == "docs.open_gaps"] == []


def test_symbols_signal_deduplicated_sorted_and_join_keys() -> None:
    md = "Calls `zeta_fn`, `alpha_fn`, and `zeta_fn` via `mod/beta.py`.\n"
    signals = extract_markdown_signals("specs/api.md", "core", md, frozenset())
    sym_sigs = [s for s in signals if s.subcategory == "arch_specs.symbols"]
    assert len(sym_sigs) == 1
    sym = sym_sigs[0]
    assert sym.status == "verified"
    assert sym.source_ref == "specs/api.md"
    assert sym.data == {"symbols": ["alpha_fn", "mod/beta.py", "zeta_fn"]}
    assert sym.join_keys == ("specs/api.md", "alpha_fn", "mod/beta.py", "zeta_fn")


# ---------------------------------------------------------------------------
# extract_markdown_signals: Fenced Code Blocks
# ---------------------------------------------------------------------------


def test_fenced_backtick_block_skips_headings_links_gaps_and_symbols() -> None:
    md = (
        "# Real Heading\n"
        "```markdown\n"
        "# Fake Heading\n"
        "[broken](missing.md)\n"
        "TODO: inside fence\n"
        "Use `inside_fence_sym`\n"
        "```\n"
        "Outside `real_sym`\n"
    )
    signals = extract_markdown_signals("docs/code.md", "docs", md, frozenset())
    assert signals[0].data["headings"] == ["Real Heading"]
    assert [s for s in signals if s.subcategory == "docs.broken_links"] == []
    assert [s for s in signals if s.subcategory == "docs.open_gaps"] == []
    sym_sigs = [s for s in signals if s.subcategory == "docs.symbols"]
    assert len(sym_sigs) == 1
    assert sym_sigs[0].data["symbols"] == ["real_sym"]


def test_fenced_tilde_block_skips_all_signals() -> None:
    md = (
        "~~~\n"
        "## Tilde Heading\n"
        "[broken](../escape.md)\n"
        "FIXME: ignore me\n"
        "`tilde_sym`\n"
        "~~~\n"
    )
    signals = extract_markdown_signals("docs/tilde.md", "docs", md, frozenset())
    assert len(signals) == 1
    assert signals[0].subcategory == "docs.pages"
    assert signals[0].data["headings"] == []


def test_fence_closing_requires_matching_char_and_at_least_opening_length() -> None:
    md = (
        "  ````md\n"
        "```\n"
        "~~~\n"
        "TODO: still inside 4-backtick fence\n"
        "  ````\n"
        "TODO: outside fence\n"
    )
    signals = extract_markdown_signals("docs/nested.md", "docs", md, frozenset())
    gaps = [s for s in signals if s.subcategory == "docs.open_gaps"]
    assert len(gaps) == 1
    assert gaps[0].source_ref == "docs/nested.md:6"


def test_inline_triple_backticks_on_single_line_not_treated_as_fence() -> None:
    md = "```inline_sym``` followed by text\nTODO: real gap on line 2\n"
    signals = extract_markdown_signals("docs/inline3.md", "docs", md, frozenset())
    gaps = [s for s in signals if s.subcategory == "docs.open_gaps"]
    syms = [s for s in signals if s.subcategory == "docs.symbols"]
    assert len(gaps) == 1
    assert gaps[0].source_ref == "docs/inline3.md:2"
    assert len(syms) == 1
    assert syms[0].data["symbols"] == ["inline_sym"]


# ---------------------------------------------------------------------------
# extract_markdown_signals: Links & Directory Links
# ---------------------------------------------------------------------------


def test_valid_file_link_and_directory_link_not_flagged() -> None:
    repo = frozenset({"README.md", "docs/other.md", "benchmarks/run_bench.py"})
    md = (
        "See [other](other.md) and [bench](../benchmarks/) "
        "and [bench2](../benchmarks/#top).\n"
    )
    signals = extract_markdown_signals("docs/index.md", "docs", md, repo)
    assert [s for s in signals if s.subcategory == "docs.broken_links"] == []


def test_directory_link_prefix_boundary_prevents_false_match() -> None:
    repo = frozenset({"benchmarks/run_bench.py"})
    md = "See [bench](bench/) for results.\n"
    signals = extract_markdown_signals("README.md", "docs", md, repo)
    broken = [s for s in signals if s.subcategory == "docs.broken_links"]
    assert len(broken) == 1
    assert broken[0].data == {
        "label": "bench",
        "target": "bench/",
        "resolved": "bench",
        "reason": "missing_target",
    }


def test_broken_missing_target_and_escapes_repo_signals() -> None:
    repo = frozenset({"README.md"})
    md = (
        "Line 1: [missing](../nope.md)\n"
        "Line 2: [escaped](../../secret.md)\n"
        "Line 3: [abs](/README.md)\n"
    )
    signals = extract_markdown_signals("docs/a.md", "docs", md, repo)
    broken = [s for s in signals if s.subcategory == "docs.broken_links"]
    assert len(broken) == 3

    assert broken[0].status == "conflict"
    assert broken[0].source_ref == "docs/a.md:1"
    assert broken[0].join_keys == ("docs/a.md", "nope.md")
    assert broken[0].data == {
        "label": "missing",
        "target": "../nope.md",
        "resolved": "nope.md",
        "reason": "missing_target",
    }

    assert broken[1].status == "conflict"
    assert broken[1].source_ref == "docs/a.md:2"
    assert broken[1].join_keys == ("docs/a.md", "../../secret.md")
    assert broken[1].data == {
        "label": "escaped",
        "target": "../../secret.md",
        "reason": "escapes_repo",
    }

    assert broken[2].status == "conflict"
    assert broken[2].source_ref == "docs/a.md:3"
    assert broken[2].data == {
        "label": "abs",
        "target": "/README.md",
        "reason": "escapes_repo",
    }


def test_image_links_and_external_links_ignored() -> None:
    md = (
        "![diagram](missing.png)\n"
        "[web](https://example.com) and [sec](#intro) and [mail](mailto:a@b.com)\n"
    )
    signals = extract_markdown_signals("docs/media.md", "docs", md, frozenset())
    assert [s for s in signals if s.subcategory == "docs.broken_links"] == []


# ---------------------------------------------------------------------------
# extract_markdown_signals: Open Gaps & Determinism
# ---------------------------------------------------------------------------


def test_gap_markers_case_insensitive_whole_word_and_one_per_line() -> None:
    md = (
        "todo: first item and FIXME second on same line\n"
        "Known Gap: pagination\n"
        "This feature is not shown yet.\n"
        "Status: (tbd) / wip\n"
        "Words like swiping, autodo, and unfixed must not match.\n"
    )
    signals = extract_markdown_signals("docs/gaps.md", "docs", md, frozenset())
    gaps = [s for s in signals if s.subcategory == "docs.open_gaps"]
    assert len(gaps) == 4
    assert [g.source_ref for g in gaps] == [
        "docs/gaps.md:1",
        "docs/gaps.md:2",
        "docs/gaps.md:3",
        "docs/gaps.md:4",
    ]
    assert [g.data["marker"] for g in gaps] == [
        "TODO",
        "KNOWN GAP",
        "NOT SHOWN YET",
        "TBD",
    ]
    assert all(g.status == "gap" for g in gaps)


def test_deterministic_outputs_across_repeated_calls() -> None:
    md = "# Title\nSee `sym_b`, `sym_a`, [bad](x.md) TODO\n"
    first = extract_markdown_signals("specs/x.md", "core", md, frozenset())
    second = extract_markdown_signals("specs/x.md", "core", md, frozenset())
    assert first == second
    assert all(isinstance(s.raw_fingerprint_input, str) and s.raw_fingerprint_input for s in first)


# ---------------------------------------------------------------------------
# extract_markdown_signals: Fail-Closed ValueError Contracts
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "excluded_path",
    [
        "AGENTS.md",
        "CLAUDE.md",
        "CONTRIBUTING.md",
        "SKILL.md",
        "sub/dir/AGENTS.md",
        "skills/foo/SKILL.md",
    ],
)
def test_rejects_excluded_constraint_files(excluded_path: str) -> None:
    with pytest.raises(ValueError):
        extract_markdown_signals(excluded_path, "docs", "# Policy\n", frozenset())


@pytest.mark.parametrize("bad_scope", ["ignored", "", "unknown", "CORE", None, 123])
def test_rejects_ignored_and_invalid_scopes(bad_scope: object) -> None:
    with pytest.raises(ValueError):
        extract_markdown_signals(
            "docs/a.md", bad_scope, "# Hi\n", frozenset()  # type: ignore[arg-type]
        )


@pytest.mark.parametrize(
    "bad_path",
    [
        "",
        "   ",
        "/docs/a.md",
        "\\docs\\a.md",
        "../a.md",
        "docs/../a.md",
        "docs/",
        None,
        42,
    ],
)
def test_rejects_invalid_rel_path(bad_path: object) -> None:
    with pytest.raises(ValueError):
        extract_markdown_signals(
            bad_path, "docs", "# Hi\n", frozenset()  # type: ignore[arg-type]
        )


@pytest.mark.parametrize("bad_content", [None, b"# bytes", 123, ["line"]])
def test_rejects_non_str_content(bad_content: object) -> None:
    with pytest.raises(ValueError):
        extract_markdown_signals(
            "docs/a.md", "docs", bad_content, frozenset()  # type: ignore[arg-type]
        )


@pytest.mark.parametrize(
    "bad_index",
    [
        ["README.md"],
        ("README.md",),
        {"README.md": True},
        "README.md",
        None,
        {"README.md", 123},
        frozenset({"README.md", None}),
    ],
)
def test_rejects_invalid_repo_path_index(bad_index: object) -> None:
    with pytest.raises(ValueError):
        extract_markdown_signals(
            "docs/a.md", "docs", "# Hi\n", bad_index  # type: ignore[arg-type]
        )


def test_accepts_both_set_and_frozenset_repo_path_index() -> None:
    md = "[ok](README.md)\n"
    assert extract_markdown_signals("guide.md", "docs", md, {"README.md"}) == (
        extract_markdown_signals("guide.md", "docs", md, frozenset({"README.md"}))
    )
