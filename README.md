# Zhiyimap v3

> Zhiyi (執藝) — from Zuo Zhuan (《左傳·襄公十四年》): 「工執藝事以諫」
> "Craftspeople hold fast to their craft to keep things in check."

English | [繁體中文](README.zh-TW.md)

**Deterministic, pure-stdlib repository fact collector and `[type:fact_id]` citation verifier** — turns any repository and upstream toolchain outputs into a single `schema_version: "3.0"` `catalog.json` with compact wide-zone Packs and on-demand Drill-Up before you or your AI agent open a single source file.

Pure Python 3.11+, zero third-party runtime dependencies. Works standalone from the CLI, in CI as a citation gate, or paired with Claude Code, Cursor, Codex, Gemini, and local small models where context windows are tight.

## Core Design (v3.0)

- **Unified Full-Scan Preset + Single Top-Level Data Receiver (`scan --intake` / `ingest` / `intake_receiver_core`)** — `zhiyimap scan` always runs a unified full scan across all 11 Types by default, automatically merging `compile_commands.json` / `build/compile_commands.json` (if present) and any `--intake` files (Universal `ctags --output-format=json`, flat tagged streams, or multi-type JSON bundles) into one `catalog.json` so `verify-report` works across every source in one shot. Partial scanning (`--only <types...>`) and standalone `ingest` are optional.
- **11 Self-Contained Domain Types** — Types never act as compilers. Each Type (`files`, `symbols`, `imports`, `complexity`, `tests`, `git_history`, `git_status`, `env_vars`, `build_config`, `ci_workflows`, `specs`) owns its `{type, status, provider, unchecked, pack, facts}` envelope and produces unprefixed, colon-free `sha1[:12]` `fact_id`s.
- **Wide-Zone Packs + On-Demand Drill-Up** — `packs` gives an agent a compact, deterministic overview of all 11 Types (each Pack capped at `<= 4096` UTF-8 bytes and `K <= 10` per list field) so it can inspect the whole repository in a few kilobytes, then drill up into exact facts with `get` / `search` / `importers`.
- **Fail-Closed Honesty** — non-Python source files, unstructured build configs (`Makefile`, `CMakeLists.txt`), unreadable or malformed files, missing `git`, or shallow clones are never guessed with regex; they are surfaced explicitly in each Type's `unchecked` list.
- **Format-Agnostic Citation Gate** — `verify-report` checks every `[type:fact_id]` citation in any Markdown or plain-text report against `catalog.json` (zero hallucinated or malformed citations).

## Quick Start

Requires Python >= 3.11. Zero third-party runtime dependencies.

```bash
# Install from PyPI (or run directly from a clone via `python3 -m zhiyimap ...`)
pip install zhiyimap

# 1a. Unified full scan (preset): all 11 Types + auto compile_commands.json + optional --intake files
zhiyimap scan /path/to/repo -o catalog.json
zhiyimap scan /path/to/cpp-repo --intake ctags.json -o catalog.json

# 1b. Optional: restrict to specific Types (--only) or ingest external output standalone
zhiyimap scan /path/to/repo --only files git_history -o catalog.json
ctags --output-format=json -R src/ | zhiyimap ingest - -o catalog.json --repo-name llama.cpp

# 2. Read compact wide-zone Packs for all 11 Types first
zhiyimap packs catalog.json

# 3. Drill up into specific Types with optional path or keyword filters
zhiyimap get catalog.json complexity imports --path-prefix src/ --limit 30
zhiyimap search catalog.json env_vars specs --query TOKEN --limit 20

# 4. Reverse-lookup importers of a module
zhiyimap importers catalog.json my_package.core --limit 30

# 5. Verify [type:fact_id] citations in an AI-written report (exit 0 = PASS, 1 = FAIL)
zhiyimap verify-report catalog.json report.md --min-citations 1
```

### GitHub Action (Scan + Citation Gate)

```yaml
- name: Build deterministic v3.0 repo map
  uses: Kai-Li-Solo-Dev/Zhiyimap@v3.0.0
  with:
    command: scan
    path: .
    out: .zhiyimap/catalog.json

- name: Verify AI-generated brief against catalog
  uses: Kai-Li-Solo-Dev/Zhiyimap@v3.0.0
  with:
    command: verify-report
    out: .zhiyimap/catalog.json
    report: .zhiyimap/pr-brief.md
    min-citations: '1'
```

## The 11 Registered Types

| Type | Built-in `scan` Provider | What It Observes (`scan` / `--intake` / `ingest`) |
|---|---|---|
| `files` | `os.walk` | POSIX file inventory, extensions, sizes, symlinks, ignored directory counts |
| `symbols` | `python.ast` | Python classes, functions, methods, async defs, line spans (non-Python files disclosed in `unchecked`; `--intake` / `ingest` merges `ctags.json` or multi-language bundles) |
| `imports` | `python.ast` | Direct, relative, and function-local Python imports with line numbers |
| `complexity` | `python.ast` | Per-function McCabe cyclomatic complexity (`CC`), max nesting depth, line count |
| `tests` | `top_down:files+symbols` | Test files and `test_*` function/method symbols derived read-only from `files` + `symbols` |
| `git_history` | `git.cli` | Bounded commit churn (`--max-commits`), top changed files, co-changing file pairs |
| `git_status` | `git.cli` | Staged, modified, untracked, and conflicted working tree paths via `git status --porcelain=v1` |
| `env_vars` | `python.ast+dotenv` | `.env` / `.env.*` keys and static literal Python AST `os.getenv` / `os.environ` lookups (non-Python files and parse errors disclosed in `unchecked`) |
| `build_config` | `stdlib:tomllib+json` | `pyproject.toml`, `package.json`, `Cargo.toml`, `__main__.py`, plus auto-ingested `compile_commands.json` (unstructured build files disclosed in `unchecked`) |
| `ci_workflows` | `github_actions.structural` | `.github/workflows/*.yml` workflow names, `on` triggers, `jobs`, and `run:` commands |
| `specs` | `structured_spec_reader` | `structure_map.md`, `units/*/spec.md`, `units/*/acceptance.json`, and `specs/` / `adr/` / `docs/specs/` / `docs/adr/` `SPEC`/`REQ`/`ACC`/`ADR` IDs and acceptance case IDs |

## Use with Your AI Agent

Point your agent to [SKILL.md](SKILL.md). The built-in workflow is four steps:

1. Run `zhiyimap scan <repo> -o catalog.json` (optionally passing `--intake <file>` for external toolchains, or `--only <types...>` for a partial scan)
2. Read `zhiyimap packs catalog.json` first (all 11 compact Packs)
3. Drill up with `get` / `search` / `importers` only on the Types needed
4. Cite exact `[type:fact_id]` tokens and gate the final report with `zhiyimap verify-report catalog.json report.md --min-citations 1`

## Architecture & Verification

- **Layer 0.5 / Layer 2 (`zhiyimap/core/`)**: 4 zero-I/O pure-stdlib Core units (`intake_receiver_core`, `catalog_collect_core`, `catalog_query_core`, `citation_verify_core`, `CC <= 6`).
- **Layer 1 (`zhiyimap/types/`)**: 11 pure-stdlib Type modules (`CC <= 6`, `nesting <= 2`, `lines <= 25` per function, strict top-down DAG).
- **Layer 3 (`zhiyimap/cli.py`)**: Thin I/O shell (`CC <= 8`, unified full-scan preset with auto `compile_commands.json`, `--intake`, optional `--only`, and standalone `ingest`).
- **Layer 4 (`SKILL.md`)**: Short, focused agent operating guide.
- **Verification**: 15 locked units (`291` AST-locked functions) and `370` passing unit tests (`pytest -p no:anyio -q`).
- Part of the [Zhiyi](https://github.com/Kai-Li-Solo-Dev/Zhiyi) toolchain alongside [Zhiyilink](https://github.com/Kai-Li-Solo-Dev/Zhiyilink), [Zhiyienv](https://github.com/Kai-Li-Solo-Dev/Zhiyienv), and [Zhiyimail](https://github.com/Kai-Li-Solo-Dev/Zhiyimail).

## License

Apache-2.0. See [LICENSE](LICENSE).
