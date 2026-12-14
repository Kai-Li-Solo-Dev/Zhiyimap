---
name: zhiyimap-architecture-report
description: Produce a high-signal architecture map, hub-module inventory, and risk brief from a Zhiyimap catalog.json without reading raw source files.
---

# Zhiyimap — Architecture Orientation & Reverse Structure Map Skill

## Your Role (This Is Not an Exam)
You are not trying to stuff every warning from `catalog.json` into a report to score points.
Your job is to **build a high-signal, readable, evidence-backed system overview and real-risk brief** (or draft a first-pass `structure_map`) for the human maintainer.

## Working Principles
1. **Orient Before Opening Code**: Run `zhiyimap list --catalog <path> --non-empty` (or `python3 intake.py ...`) to inspect the overall distribution, then selectively pull modules, public APIs, hotspots (`get` defaults to `--sort severity` so highest-CC / highest-churn items appear first), git co-change, env vars, and unparsed scripts with `get` and `importers`.
2. **Surface Only Meaningful Signals**:
   - Architectural layers and true hub modules (use `importers` to find modules depended on across the codebase).
   - Real high-risk zones (high complexity × high churn `hotspot_x_churn`, dependency cycles, substantive cross-file env var conflicts).
   - Honest blind spots (`.sh` or non-Python executables under `hotspots.unparseable` and any `capabilities.unchecked_layers` from `catalog.json`).
   - Do not inflate routine idioms or low-risk items into false alarms, and never invoke `zhiyimap decide` on the human's behalf.
3. **Cite Every Factual Claim as `[subcategory:fact_id]`**: After writing the brief, run `zhiyimap verify-report --catalog <path> --report <report.md>` (v2.2 requires at least `--min-citations 1` by default and fails closed on malformed citations) to guarantee **0 hallucinated citations** (only add `--require-all-conflicts` when the human explicitly asks for a full compliance audit).
