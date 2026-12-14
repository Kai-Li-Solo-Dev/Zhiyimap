# Zhiyimap

> Zhiyi (執藝) — from Zuo Zhuan (《左傳·襄公十四年》): 「工執藝事以諫」
> "Craftspeople hold fast to their craft to keep things in check."

English | [繁體中文](README.zh-TW.md)

**Deterministic repository fact index and citation verifier for humans and AI agents** — a zero-LLM static scanner that turns a repository into one canonical `catalog.json` before you or your agent open a single source file.

Pure Python 3.11+, zero runtime dependencies. Works standalone from the CLI, in CI as a hallucination gate, or paired with Claude Code, Cursor, Codex, Gemini, and **context-constrained local models**.

![How Zhiyimap Works](docs/images/how-it-works.jpg)

## Why Zhiyimap?

- **Zero LLM in the core, pure Python stdlib** — deterministic, fingerprinted output (`fact_id` + `sha256[:12]`), fast scans (`0.47 s`–`2.14 s` on real repositories from 76 to 463 `.py` files, `0` third-party dependencies).
- **Selective pull for both frontier and local models** — `list`, `get`, and `importers` pull only the 2–5 slices needed (`--scope`, `--path`, `--limit`) instead of grepping blindly or stuffing dozens of files into context.
- **Explicit blind spots (fail-closed `unknown`)** — non-Python source files and executable scripts (`.sh`, extensionless `#!` scripts, `.js`, `.rs`, etc.) plus dynamic `os.environ[...]` lookups are surfaced explicitly as `unknown` instead of silently disappearing, while data and cache files (`.hypothesis`, `.jsonl`, `.mmd`, `.traj`) stay noise-free.
- **One fact index, any workflow** — the scanner collects neutral facts; swapping the Skill (`SKILL_REPORT.md`, `SKILL_TASK.md`, `SKILL.md`, or your own) turns the same `catalog.json` into architecture orientation, PR/bug localization, onboarding guides, pre-refactor risk checks, or least-privilege slices for multi-agent setups.
- **0-hallucination citation gate (local & CI)** — `verify-report` checks every `[subcategory:fact_id]` cited in an AI-written brief against `catalog.json` (with opt-in `--require-all-conflicts` for strict audits). Because catalogs are deterministic, before/after snapshots can be diffed with standard tools (`diff`, `jq`) across changes.

## Quick Start

Python >= 3.11. No third-party runtime dependencies.

```bash
# Install from PyPI (or run directly from a clone with `python3 intake.py ...`)
pip install zhiyimap

# 1. Scan a repository into a deterministic catalog
zhiyimap scan /path/to/repo --out catalog.json

# 2. See which core subcategories have signals
zhiyimap list --catalog catalog.json --scope core --non-empty

# 3. Pull only the views needed for the current task (defaults to --sort severity; use --sort id for ID order)
zhiyimap get \
  interfaces.modules \
  hotspots.complexity \
  env_vars.conflicts \
  git.cochange \
  --catalog catalog.json --scope core --sort severity --limit 30

# 4. Check reverse-import blast radius (direct, relative, function-local lazy, and `from pkg import submod`)
zhiyimap importers path/to/module.py --catalog catalog.json

# 5. Verify an AI-written brief (v2.2 default: --min-citations 1, 0 hallucinated/malformed citations; exit 0 = PASS, 1 = FAIL)
zhiyimap verify-report --catalog catalog.json --report report.md

# Optional: allow 0-citation legacy briefs (--min-citations 0) or enforce all core conflicts (--require-all-conflicts)
zhiyimap verify-report --catalog catalog.json --report report.md --min-citations 0
zhiyimap verify-report --catalog catalog.json --report report.md --require-all-conflicts

# 6. Record a human decision in .intake-decisions.json (human-only; never invoked by AI)
zhiyimap decide d_env_override waive --source-ref .env.example --summary "Keep legacy key for staging" --repo /path/to/repo
```

> **v2.2 Upgrade Note (Breaking Change)**: `verify-report` now defaults to `--min-citations 1` so empty or uncited AI briefs fail closed. Existing CI workflows that verify 0-citation briefs can opt out explicitly with `--min-citations 0` (or `min-citations: '0'` in the GitHub Action). Malformed bracketed citations always fail closed regardless of `--min-citations`. `scan` also attaches top-level `capabilities.unchecked_layers` to disclose shallow clones, truncated git history, or unavailable git.

### GitHub Action (Scan + Citation Gate)

Run `scan` to produce the repo map, and optionally pair it with `verify-report` to block hallucinated citations in AI-generated PR or architecture briefs:

```yaml
- name: Build deterministic repo map
  uses: Kai-Li-Solo-Dev/Zhiyimap@v2.2.0
  with:
    command: scan
    path: .
    out: .intake/catalog.json

- name: Verify AI-generated brief against catalog
  uses: Kai-Li-Solo-Dev/Zhiyimap@v2.2.0
  with:
    command: verify-report
    out: .intake/catalog.json
    report: .intake/pr-brief.md
    require-all-conflicts: 'false'
    min-citations: '1'
```

## What It Scans

### Works on any repository (language-agnostic)

| Layer | Coverage |
|---|---|
| **Env & Deploy** | `.env*` (treating `.env.example`/`.sample`/`.template` blanks as unset placeholders), `Dockerfile*`, Shell scripts (`.sh`/`.bash`/`.zsh`, excluding script-local vars and bare `$VAR` reads from false default conflicts), plus `os.getenv` / `os.environ` in Python sources |
| **Build & CI** | `pyproject.toml` (including PEP 735 `[dependency-groups]`), `Cargo.toml`, `.github/workflows/*.yml`, manifest-vs-CI tool drift |
| **Git History** | Working tree status, recent commit churn (`git.churn`), historical co-changing file pairs (`git.cochange`, Jaccard similarity) |
| **Docs & Specs** | Markdown headings, internal link resolution, inline code symbols, constraint files (`AGENTS.md`, `SKILL.md`), and fingerprint-validated `.intake-decisions.json` |
| **Polyglot Blind Spots** | Explicit code/script suffix table (`.sh`, `.rs`, `.ts`, `.js`, `.go`, `.java`, `.c`/`.cpp`, etc.) + `#!` shebang detection for extensionless scripts surfaced as `hotspots.unparseable` |

### Deep AST layer (Python)

| Layer | Coverage |
|---|---|
| **Python AST** | Module inventory, public API symbols, direct/relative/function-local lazy imports, layered `from pkg import submod` resolution (v2.1+), cyclomatic complexity hotspots (`CC`), unreferenced core modules (excluding `__main__.py` and core-imported hubs) |

### Not yet supported

These cases are outside what Zhiyimap resolves statically today. None of them silently claims coverage:

| Case | Example | What you see |
|---|---|---|
| Dynamic string-table loaders & plugin registries | `symbol_by_name("celery.backends.rpc:RPCBackend")` | `importers` reports `0` static importers for dynamically loaded modules; verify before assuming dead code. |
| Parent-package & wildcard imports | `import pkg`, `from pkg import *` | Surfaced separately as unconfirmed candidates rather than confirmed submodule importers; confirmed `from pkg import submod`, `from pkg.submod import ...`, and `import pkg.submod` are tracked directly. |
| Non-Python AST analysis | `.sh`, `.ts`, `.rs`, `.go`, extensionless `#!` scripts | Surfaced fail-closed under `hotspots.unparseable` (`status="unknown"`); `.sh`/`.bash`/`.zsh` still extract env vars, and Git/CI/Docs layers still run repo-wide. |
| Runtime & cross-service tracing | Microservice RPCs, DB schemas, feature flags, live traffic | Out of scope for single-repo static reconnaissance. |
| Legacy build configs without `pyproject.toml` deps | `setup.py`, `tox.ini` | `build_ci.dependencies` reports `0` declared tools for manifests that do not list dependencies in `pyproject.toml` or `Cargo.toml`. |

## Use with Your AI Agent

![One Catalog, Multiple AI Skills](docs/images/ai-skill-workflow.jpg)

Copy a task-matched Skill into your agent's skills/instructions directory:

| Skill | Use case | Example prompt |
|---|---|---|
| [SKILL_REPORT.md](SKILL_REPORT.md) | Architecture orientation, reverse-mapping `structure_map`, risk brief | *"Scan this repo and give me an architecture map, key hub modules, top risks, and blind spots without reading source files."* |
| [SKILL_TASK.md](SKILL_TASK.md) | PR review, bug localization, blast-radius check | *"Locate why RPC replies time out on short-lived threads—query the catalog first and open only the minimal files needed."* |
| [SKILL.md](SKILL.md) | Strict full-repo compliance audit (with `--require-all-conflicts`) | *"Produce a full blind-spot brief covering every core conflict and verify it fail-closed."* |

Because `catalog.json` is neutral and queryable, you can also author custom Skills on top of the same index—for example, onboarding walkthroughs, pre-refactor blast-radius checks, env/CI audits, or multi-agent pipelines where one agent only receives scoped slices while another audits citations.

## Optional Configuration (`.intake-scope.json`)

`zhiyimap` works out of the box with universal ignore defaults (`.git`, `node_modules`, `.venv`, `__pycache__`, `dist`, `build`, `target`, `.hypothesis`, etc.) and 5-state path scoping (`ignored`, `core`, `tests`, `examples`, `docs`). Repo-specific overrides live in `.intake-scope.json`:

```json
{
  "custom_overrides": [
    ["docs/**", "docs"],
    ["t/**", "tests"]
  ],
  "custom_ignores": [
    "vendor/**",
    "generated/**"
  ]
}
```

## Real-World Runs

| Repository | Scale & Scan Time | Zero-Read Architecture Map (`verify-report`) | Blind Closed-Issue Localization |
|---|---|---|---|
| **Aider** (`Aider-AI/aider`) | 147 `.py` (1.38 s) | `PASS` (0 hallucinated); flagged `main.py` (CC 168), `models.py` churn/co-change, `AIDER_DOCKER_IMAGE` conflict | Issue `#4724`: exact fix opening **2 / 147** files |
| **SWE-agent** (`SWE-agent/SWE-agent`) | 100 `.py` + 17 `.sh` (0.47 s) | `PASS` (0 hallucinated); caught Shell-vs-Python `WEB_BROWSER_PORT` mismatch (`19321` vs `8009`) | Issue `#1284`: exact `threading.local()` fix opening **3 / 100** files |
| **browser-use** (`browser-use/browser-use`) | 76 `.py` + 3 `.sh` (0.90 s) | `PASS` (18 queries, 75 citations, 0 hallucinated); flagged `telemetry/stats.py` as sole `hotspot_x_churn` | Commit `5b58a6a`: exact JWT scrub fix opening **1 / 76** files |
| **Celery** (`celery/celery`) | 463 `.py` + 6 `.sh` (2.14 s) | `PASS` (24 queries, 129 citations, 0 hallucinated); mapped 161 core modules, `build_tracer` (CC 101), `base.py <-> _state.py` cycle | PR `#10970`: exact `Celery.thread_oid` fix opening **2 / 463** files (0.43%) |

## Architecture & Tests

- **11 pure stdlib cores** under `zhiyimap/units/` (zero I/O, AST McCabe `CC <= 9`, hard cap `<= 10`) + **1 thin I/O CLI shell** (`zhiyimap/cli.py`, with `intake.py` wrapper).
- **972 unit tests** across all 11 cores and the CLI (`pytest tests/` completes in `~1 s`).
- Part of the [Zhiyi](https://github.com/Kai-Li-Solo-Dev/Zhiyi) toolchain alongside [Zhiyilink](https://github.com/Kai-Li-Solo-Dev/Zhiyilink), [Zhiyienv](https://github.com/Kai-Li-Solo-Dev/Zhiyienv), and [Zhiyimail](https://github.com/Kai-Li-Solo-Dev/Zhiyimail).

## License

Apache-2.0. See [LICENSE](LICENSE).
