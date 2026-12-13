#!/usr/bin/env python3
"""Backward-compatible repo-root entry point for Zhiyimap CLI."""

from __future__ import annotations

from zhiyimap.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
