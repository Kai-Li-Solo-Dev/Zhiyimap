"""Pure Markdown raw-signal extractor for arch_specs and docs."""

from dataclasses import dataclass
import re

__all__ = [
    "ALLOWED_SCOPES",
    "EXCLUDED_CONSTRAINT_FILES",
    "GAP_MARKERS",
    "MAX_SUMMARY_HEADINGS",
    "RawSignal",
    "extract_inline_code_symbols",
    "extract_markdown_signals",
    "resolve_relative_posix_link",
]

ALLOWED_SCOPES: frozenset[str] = frozenset({"core", "tests", "examples", "docs"})

EXCLUDED_CONSTRAINT_FILES: frozenset[str] = frozenset({
    "AGENTS.md",
    "CLAUDE.md",
    "CONTRIBUTING.md",
    "SKILL.md",
})

GAP_MARKERS: tuple[str, ...] = (
    "TODO",
    "FIXME",
    "TBD",
    "KNOWN GAP",
    "NOT SHOWN YET",
    "WIP",
)

MAX_SUMMARY_HEADINGS: int = 12

_IGNORED_LINK_SCHEMES: tuple[str, ...] = (
    "http://",
    "https://",
    "mailto:",
    "data:",
    "tel:",
)
_SYMBOL_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_./:-]*")
_FENCE_OPEN_RE = re.compile(r"^[ ]{0,3}(`{3,}|~{3,})(.*)\Z")
_HEADING_RE = re.compile(r"^[ ]{0,3}(#{1,3})[ \t]+(.+?)(?:[ \t]+#+[ \t]*)?\Z")
_LINK_RE = re.compile(r"(?<!!)\[([^\]]+)\]\(([^)]+)\)")
_GAP_RE = re.compile(
    r"\b(" + "|".join(re.escape(marker) for marker in GAP_MARKERS) + r")\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class RawSignal:
    category: str
    subcategory: str
    scope: str
    status: str
    source_ref: str
    summary: str
    join_keys: tuple[str, ...]
    raw_fingerprint_input: str
    data: dict[str, object]


def _validate_rel_path(rel_path: str) -> str:
    if not isinstance(rel_path, str) or rel_path.strip() == "":
        raise ValueError("rel_path must be a non-empty str")
    norm = rel_path.replace("\\", "/")
    if norm.startswith("/") or norm.endswith("/"):
        raise ValueError("rel_path must not start or end with '/'")
    if ".." in norm.split("/"):
        raise ValueError("rel_path must not contain '..' path segments")
    filename = norm.rsplit("/", 1)[-1]
    if filename in EXCLUDED_CONSTRAINT_FILES:
        raise ValueError(f"excluded constraint file: {filename}")
    return norm


def _validate_inputs(
    rel_path: str,
    scope: str,
    content: str,
    repo_path_index: frozenset[str] | set[str],
) -> str:
    norm_rel_path = _validate_rel_path(rel_path)
    if not isinstance(scope, str) or scope not in ALLOWED_SCOPES:
        raise ValueError(f"invalid scope: {scope!r}")
    if not isinstance(content, str):
        raise ValueError("content must be a str")
    if not isinstance(repo_path_index, (set, frozenset)):
        raise ValueError("repo_path_index must be a set or frozenset")
    if any(not isinstance(item, str) for item in repo_path_index):
        raise ValueError("repo_path_index must contain only str elements")
    return norm_rel_path


def _normalize_link_target(raw_target: str) -> str | None:
    target = raw_target.strip()
    if target.startswith("<") and target.endswith(">"):
        target = target[1:-1].strip()
    if not target or target.startswith("#"):
        return None
    if target.lower().startswith(_IGNORED_LINK_SCHEMES):
        return None
    target = target.split("#", 1)[0].split("?", 1)[0].strip()
    if not target:
        return None
    target = target.replace("\\", "/")
    if target.startswith("/"):
        return ""
    return target.rstrip("/")


def _parent_posix_parts(source_rel_path: str) -> list[str]:
    norm_source = source_rel_path.replace("\\", "/")
    return [part for part in norm_source.split("/")[:-1] if part and part != "."]


def _resolve_posix_segments(parent_parts: list[str], target: str) -> str:
    stack = list(parent_parts)
    for seg in target.split("/"):
        if seg in ("", "."):
            continue
        if seg == "..":
            if not stack:
                return ""
            stack.pop()
        else:
            stack.append(seg)
    return "/".join(stack)


def resolve_relative_posix_link(source_rel_path: str, raw_target: str) -> str | None:
    if not isinstance(source_rel_path, str) or source_rel_path.strip() == "":
        raise ValueError("source_rel_path must be a non-empty str")
    if not isinstance(raw_target, str):
        raise ValueError("raw_target must be a str")
    target = _normalize_link_target(raw_target)
    if target is None or target == "":
        return target
    return _resolve_posix_segments(_parent_posix_parts(source_rel_path), target)


def _find_closing_backticks(line: str, start: int, count: int) -> int:
    length = len(line)
    idx = start
    while idx < length:
        if line[idx] != "`":
            idx += 1
            continue
        end = idx
        while end < length and line[end] == "`":
            end += 1
        if end - idx == count:
            return idx
        idx = end
    return -1


def _parse_inline_code(line: str) -> tuple[list[str], str]:
    spans: list[str] = []
    out: list[str] = []
    length = len(line)
    idx = 0
    while idx < length:
        if line[idx] != "`":
            out.append(line[idx])
            idx += 1
            continue
        run_end = idx
        while run_end < length and line[run_end] == "`":
            run_end += 1
        count = run_end - idx
        close_idx = _find_closing_backticks(line, run_end, count)
        if close_idx == -1:
            out.append(line[idx:run_end])
            idx = run_end
        else:
            spans.append(line[run_end:close_idx])
            out.append(" ")
            idx = close_idx + count
    return spans, "".join(out)


def _is_valid_symbol(token: str) -> bool:
    if not (2 <= len(token) <= 80):
        return False
    if _SYMBOL_RE.fullmatch(token) is None:
        return False
    return not token.lower().startswith(("http://", "https://"))


def extract_inline_code_symbols(line: str) -> tuple[str, ...]:
    if not isinstance(line, str):
        raise ValueError("line must be a str")
    spans, _ = _parse_inline_code(line)
    return tuple(filter(_is_valid_symbol, spans))


def _update_fence_state(
    line: str,
    active_fence: tuple[str, int] | None,
) -> tuple[tuple[str, int] | None, bool]:
    if active_fence is not None:
        fence_char, fence_len = active_fence
        close_pattern = rf"^[ ]{{0,3}}{re.escape(fence_char)}{{{fence_len},}}[ \t]*\Z"
        if re.match(close_pattern, line):
            return None, True
        return active_fence, True
    match = _FENCE_OPEN_RE.match(line)
    if match is None:
        return None, False
    fence_str, info_str = match.group(1), match.group(2)
    if fence_str[0] == "`" and "`" in info_str:
        return None, False
    return (fence_str[0], len(fence_str)), True


def _extract_heading(line: str) -> str | None:
    match = _HEADING_RE.match(line)
    if match is None:
        return None
    text = match.group(2).strip()
    return text if text else None


def _maybe_append_heading(headings: list[str], line: str) -> None:
    if len(headings) >= MAX_SUMMARY_HEADINGS:
        return
    heading = _extract_heading(line)
    if heading is not None:
        headings.append(heading)


def _target_exists(resolved: str, repo_path_index: frozenset[str] | set[str]) -> bool:
    if resolved in repo_path_index:
        return True
    prefix = f"{resolved}/"
    return any(p.startswith(prefix) for p in repo_path_index)


def _scan_line_links(
    rel_path: str,
    scope: str,
    category: str,
    line_no: int,
    stripped_line: str,
    repo_path_index: frozenset[str] | set[str],
) -> list[RawSignal]:
    signals: list[RawSignal] = []
    subcategory = f"{category}.broken_links"
    source_ref = f"{rel_path}:{line_no}"
    for match in _LINK_RE.finditer(stripped_line):
        label, raw_target = match.group(1), match.group(2)
        resolved = resolve_relative_posix_link(rel_path, raw_target)
        if resolved is None:
            continue
        if resolved == "":
            signals.append(
                RawSignal(
                    category=category,
                    subcategory=subcategory,
                    scope=scope,
                    status="conflict",
                    source_ref=source_ref,
                    summary=f"Link target escapes repository root: {raw_target}",
                    join_keys=(rel_path, raw_target),
                    raw_fingerprint_input=(
                        f"{subcategory}|{source_ref}|{raw_target}|escapes_repo"
                    ),
                    data={"label": label, "target": raw_target, "reason": "escapes_repo"},
                )
            )
        elif not _target_exists(resolved, repo_path_index):
            signals.append(
                RawSignal(
                    category=category,
                    subcategory=subcategory,
                    scope=scope,
                    status="conflict",
                    source_ref=source_ref,
                    summary=f"Broken local link target: {resolved}",
                    join_keys=(rel_path, resolved),
                    raw_fingerprint_input=(
                        f"{subcategory}|{source_ref}|{resolved}|missing_target"
                    ),
                    data={
                        "label": label,
                        "target": raw_target,
                        "resolved": resolved,
                        "reason": "missing_target",
                    },
                )
            )
    return signals


def _scan_line_gap(
    rel_path: str,
    scope: str,
    category: str,
    line_no: int,
    stripped_line: str,
) -> RawSignal | None:
    match = _GAP_RE.search(stripped_line)
    if match is None:
        return None
    marker = match.group(1).upper()
    cleaned_text = stripped_line.strip()
    subcategory = f"{category}.open_gaps"
    source_ref = f"{rel_path}:{line_no}"
    return RawSignal(
        category=category,
        subcategory=subcategory,
        scope=scope,
        status="gap",
        source_ref=source_ref,
        summary=f"Open gap ({marker}) at {source_ref}",
        join_keys=(rel_path, marker),
        raw_fingerprint_input=f"{subcategory}|{source_ref}|{marker}|{cleaned_text}",
        data={"marker": marker, "line": line_no, "text": cleaned_text},
    )


def _build_summary_signal(
    rel_path: str,
    scope: str,
    category: str,
    line_count: int,
    headings: list[str],
) -> RawSignal:
    subcategory = "arch_specs.maps" if category == "arch_specs" else "docs.pages"
    return RawSignal(
        category=category,
        subcategory=subcategory,
        scope=scope,
        status="verified",
        source_ref=rel_path,
        summary=f"Markdown document {rel_path} ({line_count} lines, {len(headings)} headings)",
        join_keys=(rel_path,),
        raw_fingerprint_input=(
            f"{subcategory}|{rel_path}|{line_count}|" + "|".join(headings)
        ),
        data={"lines": line_count, "headings": headings},
    )


def _build_symbols_signal(
    rel_path: str,
    scope: str,
    category: str,
    symbols: set[str],
) -> RawSignal | None:
    if not symbols:
        return None
    sorted_symbols = sorted(symbols)
    subcategory = f"{category}.symbols"
    return RawSignal(
        category=category,
        subcategory=subcategory,
        scope=scope,
        status="verified",
        source_ref=rel_path,
        summary=f"Extracted {len(sorted_symbols)} inline-code symbol(s) from {rel_path}",
        join_keys=(rel_path, *sorted_symbols),
        raw_fingerprint_input=f"{subcategory}|{rel_path}|" + ",".join(sorted_symbols),
        data={"symbols": sorted_symbols},
    )


def extract_markdown_signals(
    rel_path: str,
    scope: str,
    content: str,
    repo_path_index: frozenset[str] | set[str],
) -> tuple[RawSignal, ...]:
    norm_rel_path = _validate_inputs(rel_path, scope, content, repo_path_index)
    category = "arch_specs" if scope == "core" else "docs"
    lines = content.splitlines()
    headings: list[str] = []
    seen_symbols: set[str] = set()
    line_signals: list[RawSignal] = []
    active_fence: tuple[str, int] | None = None

    for line_no, line in enumerate(lines, start=1):
        active_fence, skip = _update_fence_state(line, active_fence)
        if skip:
            continue
        spans, stripped_line = _parse_inline_code(line)
        seen_symbols.update(filter(_is_valid_symbol, spans))
        _maybe_append_heading(headings, line)
        line_signals.extend(
            _scan_line_links(
                norm_rel_path, scope, category, line_no, stripped_line, repo_path_index
            )
        )
        gap_signal = _scan_line_gap(
            norm_rel_path, scope, category, line_no, stripped_line
        )
        if gap_signal is not None:
            line_signals.append(gap_signal)

    signals: list[RawSignal] = [
        _build_summary_signal(norm_rel_path, scope, category, len(lines), headings)
    ]
    signals.extend(line_signals)
    symbols_signal = _build_symbols_signal(norm_rel_path, scope, category, seen_symbols)
    if symbols_signal is not None:
        signals.append(symbols_signal)
    return tuple(signals)
