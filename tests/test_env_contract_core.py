"""Grading test suite for env_contract_core (v2.0)."""

from dataclasses import FrozenInstanceError
import pytest

from env_contract_core import (
    ALLOWED_SCOPES,
    DYNAMIC_DEFAULT_SENTINEL,
    REQUIRED_SENTINEL,
    SHELL_BUILTIN_VARS,
    UNSET_SENTINEL,
    EnvObservation,
    RawSignal,
    build_env_signals,
    extract_env_from_dockerfile,
    extract_env_from_dotenv,
    extract_env_from_python,
    extract_env_from_shell,
)


# ---------------------------------------------------------------------------
# 1. Constants & Frozen Data Models
# ---------------------------------------------------------------------------


def test_constants_exact_values() -> None:
    assert ALLOWED_SCOPES == frozenset({"core", "tests", "examples", "docs"})
    assert "ignored" not in ALLOWED_SCOPES
    assert REQUIRED_SENTINEL == "<REQUIRED>"
    assert DYNAMIC_DEFAULT_SENTINEL == "<DYNAMIC_DEFAULT>"
    assert UNSET_SENTINEL == "<UNSET>"
    assert SHELL_BUILTIN_VARS == frozenset(
        {
            "PATH",
            "HOME",
            "PWD",
            "OLDPWD",
            "USER",
            "SHELL",
            "IFS",
            "LINENO",
            "BASH_SOURCE",
            "FUNCNAME",
            "PIPESTATUS",
            "RANDOM",
            "SECONDS",
            "SHLVL",
            "TMPDIR",
            "TERM",
            "LANG",
            "LC_ALL",
            "UID",
            "EUID",
            "PPID",
            "HOSTNAME",
            "OPTARG",
            "OPTIND",
        }
    )


def test_dataclasses_are_frozen() -> None:
    obs = EnvObservation(
        var="APP_ENV",
        scope="core",
        source_ref="app.py:1",
        source_kind="python",
        kind="reference",
        default_repr="'prod'",
        detail="",
    )
    with pytest.raises(FrozenInstanceError):
        obs.var = "OTHER"  # type: ignore[misc]

    sig = RawSignal(
        category="env_vars",
        subcategory="env_vars.references",
        scope="core",
        status="verified",
        source_ref="app.py:1",
        summary="Env var APP_ENV in core (1 location(s))",
        join_keys=("env:APP_ENV", "scope:core"),
        raw_fingerprint_input="env_vars.references|core|APP_ENV|'prod'|app.py:1",
        data={"var": "APP_ENV"},
    )
    with pytest.raises(FrozenInstanceError):
        sig.status = "conflict"  # type: ignore[misc]


# ---------------------------------------------------------------------------
# 2. Python AST Extraction
# ---------------------------------------------------------------------------


def test_python_getenv_and_environ_get_literals_and_defaults() -> None:
    code = (
        "import os\n"
        "a = os.getenv('A')\n"
        "b = os.getenv('B', 'prod')\n"
        "c = os.getenv('C', '')\n"
        "d = os.getenv('D', None)\n"
        "e = os.getenv('E', 8080)\n"
        "f = os.getenv('F', -1)\n"
        "g = os.getenv(key='G', default='kw')\n"
        "h = os.environ.get('H')\n"
        "i = os.environ.get('I', 'fallback')\n"
        "j = os.environ['J']\n"
    )
    obs = extract_env_from_python("src/config.py", "core", code)
    got = [(o.var, o.default_repr, o.source_ref, o.source_kind, o.kind) for o in obs]
    assert got == [
        ("A", "None", "src/config.py:2", "python", "reference"),
        ("B", "'prod'", "src/config.py:3", "python", "reference"),
        ("C", "''", "src/config.py:4", "python", "reference"),
        ("D", "None", "src/config.py:5", "python", "reference"),
        ("E", "8080", "src/config.py:6", "python", "reference"),
        ("F", "-1", "src/config.py:7", "python", "reference"),
        ("G", "'kw'", "src/config.py:8", "python", "reference"),
        ("H", "None", "src/config.py:9", "python", "reference"),
        ("I", "'fallback'", "src/config.py:10", "python", "reference"),
        ("J", REQUIRED_SENTINEL, "src/config.py:11", "python", "reference"),
    ]


def test_python_dynamic_default_expressions() -> None:
    code = (
        "import os\n"
        "DEFAULT_HOST = 'localhost'\n"
        "x = os.getenv('HOST', DEFAULT_HOST)\n"
        "y = os.environ.get('PORT', get_port())\n"
    )
    obs = extract_env_from_python("src/net.py", "core", code)
    assert [(o.var, o.default_repr, o.kind) for o in obs] == [
        ("HOST", DYNAMIC_DEFAULT_SENTINEL, "reference"),
        ("PORT", DYNAMIC_DEFAULT_SENTINEL, "reference"),
    ]


def test_python_ignores_store_and_del_writes() -> None:
    code = (
        "import os\n"
        "os.environ['WRITE_ONLY'] = '1'\n"
        "del os.environ['DEL_ONLY']\n"
        "val = os.environ['READ_ONLY']\n"
    )
    obs = extract_env_from_python("tests/test_env.py", "tests", code)
    assert len(obs) == 1
    assert obs[0].var == "READ_ONLY"
    assert obs[0].default_repr == REQUIRED_SENTINEL
    assert obs[0].source_ref == "tests/test_env.py:4"


def test_python_ignores_comments_docstrings_and_plain_strings() -> None:
    code = (
        '"""Module docstring mentioning os.getenv("DOC_VAR") and os.environ["DOC_REQ"]."""\n'
        "# os.getenv('COMMENT_VAR')\n"
        "# os.environ['COMMENT_REQ']\n"
        "MSG = \"os.environ.get('STRING_VAR')\"\n"
        "import os\n"
        "REAL = os.getenv('REAL_VAR', 'ok')\n"
    )
    obs = extract_env_from_python("src/app.py", "core", code)
    assert len(obs) == 1
    assert obs[0].var == "REAL_VAR"
    assert obs[0].default_repr == "'ok'"


def test_python_dynamic_keys_fail_closed() -> None:
    code = (
        "import os\n"
        "k = 'DYNAMIC'\n"
        "a = os.getenv(k)\n"
        "b = os.environ[f'{k}_SUFFIX']\n"
        "c = os.environ.get(make_key(), 'x')\n"
        "d = os.getenv('')\n"
        "e = os.getenv()\n"
    )
    obs = extract_env_from_python("src/dyn.py", "core", code)
    assert len(obs) == 5
    for item in obs:
        assert item.var == ""
        assert item.kind == "unknown_dynamic"
        assert item.source_kind == "python"
        assert item.default_repr == ""
        assert item.detail != ""
    assert [o.source_ref for o in obs] == [
        "src/dyn.py:3",
        "src/dyn.py:4",
        "src/dyn.py:5",
        "src/dyn.py:6",
        "src/dyn.py:7",
    ]


def test_python_syntax_error_fail_closed() -> None:
    bad_code = "import os\ndef broken(:\n    os.getenv('X')\n"
    obs = extract_env_from_python("src/broken.py", "core", bad_code)
    assert len(obs) == 1
    item = obs[0]
    assert item.var == ""
    assert item.scope == "core"
    assert item.source_ref == "src/broken.py:2"
    assert item.source_kind == "python"
    assert item.kind == "syntax_error"
    assert item.default_repr == ""
    assert item.detail != ""


# ---------------------------------------------------------------------------
# 3. Dotenv Extraction (v1.0 + v2.0)
# ---------------------------------------------------------------------------


def test_dotenv_export_quotes_empty_and_inline_comments() -> None:
    content = (
        "# top comment\n"
        "\n"
        "APP_ENV=prod\n"
        "export PORT=8080 # inline comment\n"
        "EMPTY_VAR=\n"
        'DOUBLE_QUOTED="hello # not a comment" # trailing comment\n'
        "SINGLE_QUOTED='  spaced # keep  '\n"
        "URL=https://example.com/path#anchor\n"
        "NOT_A_VALID_LINE\n"
        "123INVALID=foo\n"
    )
    obs = extract_env_from_dotenv(".env.example", "examples", content)
    got = [(o.var, o.default_repr, o.source_ref, o.source_kind, o.kind) for o in obs]
    assert got == [
        ("APP_ENV", "'prod'", ".env.example:3", "dotenv", "declaration"),
        ("PORT", "'8080'", ".env.example:4", "dotenv", "declaration"),
        ("EMPTY_VAR", UNSET_SENTINEL, ".env.example:5", "dotenv", "declaration"),
        ("DOUBLE_QUOTED", "'hello # not a comment'", ".env.example:6", "dotenv", "declaration"),
        ("SINGLE_QUOTED", "'  spaced # keep  '", ".env.example:7", "dotenv", "declaration"),
        ("URL", "'https://example.com/path#anchor'", ".env.example:8", "dotenv", "declaration"),
    ]


@pytest.mark.parametrize(
    "rel_path",
    [
        ".env.example",
        "config/.env.local.example",
        ".env.sample",
        "deploy/.env.template",
        "CONFIG/.ENV.EXAMPLE",
        "sub/.env.Sample",
        ".env.TEMPLATE",
    ],
)
def test_dotenv_template_empty_values_emit_unset_sentinel(rel_path: str) -> None:
    content = (
        "API_KEY=\n"
        'EMPTY_DOUBLE=""\n'
        "EMPTY_SINGLE=''\n"
        "export EXPORTED_EMPTY= # placeholder comment\n"
        "PORT=8080\n"
        'SPACED=" "\n'
    )
    obs = extract_env_from_dotenv(rel_path, "core", content)
    got = [(o.var, o.default_repr, o.source_ref, o.source_kind, o.kind) for o in obs]
    assert got == [
        ("API_KEY", UNSET_SENTINEL, f"{rel_path}:1", "dotenv", "declaration"),
        ("EMPTY_DOUBLE", UNSET_SENTINEL, f"{rel_path}:2", "dotenv", "declaration"),
        ("EMPTY_SINGLE", UNSET_SENTINEL, f"{rel_path}:3", "dotenv", "declaration"),
        ("EXPORTED_EMPTY", UNSET_SENTINEL, f"{rel_path}:4", "dotenv", "declaration"),
        ("PORT", "'8080'", f"{rel_path}:5", "dotenv", "declaration"),
        ("SPACED", "' '", f"{rel_path}:6", "dotenv", "declaration"),
    ]


@pytest.mark.parametrize(
    "rel_path",
    [
        ".env",
        "config/.env.local",
        ".env.prod",
        ".env.example.bak",
    ],
)
def test_dotenv_regular_files_keep_empty_string_default(rel_path: str) -> None:
    content = (
        "API_KEY=\n"
        'EMPTY_DOUBLE=""\n'
        "EMPTY_SINGLE=''\n"
        "PORT=8080\n"
    )
    obs = extract_env_from_dotenv(rel_path, "core", content)
    got = [(o.var, o.default_repr, o.source_ref, o.source_kind, o.kind) for o in obs]
    assert got == [
        ("API_KEY", "''", f"{rel_path}:1", "dotenv", "declaration"),
        ("EMPTY_DOUBLE", "''", f"{rel_path}:2", "dotenv", "declaration"),
        ("EMPTY_SINGLE", "''", f"{rel_path}:3", "dotenv", "declaration"),
        ("PORT", "'8080'", f"{rel_path}:4", "dotenv", "declaration"),
    ]


# ---------------------------------------------------------------------------
# 4. Dockerfile Extraction
# ---------------------------------------------------------------------------


def test_dockerfile_env_and_arg_forms() -> None:
    content = (
        "FROM python:3.11-slim\n"
        "# ENV IGNORED=1\n"
        "ARG BUILD_SECRET\n"
        "ARG APP_VERSION=1.2.3\n"
        "ENV PORT=8080\n"
        'ENV A=1 B="two words" C=\'three\' EMPTY=\n'
        "env LEGACY_VAR hello world\n"
        'ENV QUOTED_LEGACY "quoted value"\n'
        "RUN echo ENV NOT_ENV=1\n"
    )
    obs = extract_env_from_dockerfile("Dockerfile", "core", content)
    got = [(o.var, o.default_repr, o.source_ref, o.source_kind, o.kind) for o in obs]
    assert got == [
        ("BUILD_SECRET", UNSET_SENTINEL, "Dockerfile:3", "dockerfile", "declaration"),
        ("APP_VERSION", "'1.2.3'", "Dockerfile:4", "dockerfile", "declaration"),
        ("PORT", "'8080'", "Dockerfile:5", "dockerfile", "declaration"),
        ("A", "'1'", "Dockerfile:6", "dockerfile", "declaration"),
        ("B", "'two words'", "Dockerfile:6", "dockerfile", "declaration"),
        ("C", "'three'", "Dockerfile:6", "dockerfile", "declaration"),
        ("EMPTY", "''", "Dockerfile:6", "dockerfile", "declaration"),
        ("LEGACY_VAR", "'hello world'", "Dockerfile:7", "dockerfile", "declaration"),
        ("QUOTED_LEGACY", "'quoted value'", "Dockerfile:8", "dockerfile", "declaration"),
    ]


# ---------------------------------------------------------------------------
# 5. Shell Script Extraction (v1.1 + v1.2)
# ---------------------------------------------------------------------------


def test_shell_default_expansions() -> None:
    content = (
        "#!/usr/bin/env bash\n"
        'echo "${APP_PORT:-8080}"\n'
        'echo "${LOG_LEVEL-info}"\n'
        'echo "${APP_ENV:=prod}"\n'
        'echo "${REGION=us-east-1}"\n'
        'echo "${EMPTY_DEF:-}"\n'
        'echo "${QUOTED_DEF:-\"hello world\"}"\n'
        "echo \"${SINGLE_DEF:-'single val'}\"\n"
        'echo "${HOST:-$FALLBACK_HOST}"\n'
    )
    obs = extract_env_from_shell("scripts/run.sh", "core", content)
    got = [(o.var, o.default_repr, o.source_ref, o.source_kind, o.kind) for o in obs]
    assert got == [
        ("APP_PORT", "'8080'", "scripts/run.sh:2", "shell", "reference"),
        ("LOG_LEVEL", "'info'", "scripts/run.sh:3", "shell", "reference"),
        ("APP_ENV", "'prod'", "scripts/run.sh:4", "shell", "reference"),
        ("REGION", "'us-east-1'", "scripts/run.sh:5", "shell", "reference"),
        ("EMPTY_DEF", "''", "scripts/run.sh:6", "shell", "reference"),
        ("QUOTED_DEF", "'hello world'", "scripts/run.sh:7", "shell", "reference"),
        ("SINGLE_DEF", "'single val'", "scripts/run.sh:8", "shell", "reference"),
        ("HOST", DYNAMIC_DEFAULT_SENTINEL, "scripts/run.sh:9", "shell", "reference"),
    ]


def test_shell_required_expansions() -> None:
    content = (
        'API="${API_KEY:?API_KEY must be set}"\n'
        'TOK="${SECRET_TOKEN?missing token}"\n'
        'PASS="${DB_PASS:?}"\n'
    )
    obs = extract_env_from_shell("scripts/auth.sh", "core", content)
    got = [(o.var, o.default_repr, o.source_ref, o.source_kind, o.kind) for o in obs]
    assert got == [
        ("API_KEY", REQUIRED_SENTINEL, "scripts/auth.sh:1", "shell", "reference"),
        ("SECRET_TOKEN", REQUIRED_SENTINEL, "scripts/auth.sh:2", "shell", "reference"),
        ("DB_PASS", REQUIRED_SENTINEL, "scripts/auth.sh:3", "shell", "reference"),
    ]


def test_shell_plain_reads_escaping_and_non_overlap() -> None:
    content = (
        'echo "${APP_HOST}" "$APP_PORT"\n'
        'echo "prefix_${BUILD_TAG}_suffix" "$API_BASE/v1"\n'
        'echo "\\$ESCAPED_VAR" "\\${ESCAPED_BRACED}"\n'
        'echo "$lower_var" "$X" "$FOObar"\n'
        'echo "${DEFAULTED:-1}" "${REQUIRED_VAR:?req}" "$PLAIN_ONLY"\n'
    )
    obs = extract_env_from_shell("scripts/read.sh", "core", content)
    got = [(o.var, o.default_repr, o.source_ref, o.source_kind, o.kind) for o in obs]
    assert got == [
        ("APP_HOST", UNSET_SENTINEL, "scripts/read.sh:1", "shell", "reference"),
        ("APP_PORT", UNSET_SENTINEL, "scripts/read.sh:1", "shell", "reference"),
        ("BUILD_TAG", UNSET_SENTINEL, "scripts/read.sh:2", "shell", "reference"),
        ("API_BASE", UNSET_SENTINEL, "scripts/read.sh:2", "shell", "reference"),
        ("DEFAULTED", "'1'", "scripts/read.sh:5", "shell", "reference"),
        ("REQUIRED_VAR", REQUIRED_SENTINEL, "scripts/read.sh:5", "shell", "reference"),
        ("PLAIN_ONLY", UNSET_SENTINEL, "scripts/read.sh:5", "shell", "reference"),
    ]


def test_shell_export_declarations() -> None:
    content = (
        "export APP_ENV=prod\n"
        'export NOTE="hello # world"\n'
        "export SINGLE='spaced val'\n"
        "export EMPTY_VAR=\n"
        'export API_URL="$BASE_URL/v1"\n'
        "export FIRST_VAR=1; export SECOND_VAR=2\n"
        "export lower_var=1\n"
        "export A=1\n"
        "export NO_EQUALS\n"
    )
    obs = extract_env_from_shell("scripts/env.sh", "core", content)
    got = [(o.var, o.default_repr, o.source_ref, o.source_kind, o.kind) for o in obs]
    assert got == [
        ("APP_ENV", "'prod'", "scripts/env.sh:1", "shell", "declaration"),
        ("NOTE", "'hello # world'", "scripts/env.sh:2", "shell", "declaration"),
        ("SINGLE", "'spaced val'", "scripts/env.sh:3", "shell", "declaration"),
        ("EMPTY_VAR", "''", "scripts/env.sh:4", "shell", "declaration"),
        ("API_URL", DYNAMIC_DEFAULT_SENTINEL, "scripts/env.sh:5", "shell", "declaration"),
        ("FIRST_VAR", "'1'", "scripts/env.sh:6", "shell", "declaration"),
        ("SECOND_VAR", "'2'", "scripts/env.sh:6", "shell", "declaration"),
    ]


def test_shell_indirect_dynamic_fail_closed() -> None:
    content = (
        'val="${!DYN_NAME}"\n'
        'echo "${!PREFIX_*}"\n'
        'echo "\\${!ESCAPED_DYN}"\n'
    )
    obs = extract_env_from_shell("scripts/dyn.sh", "core", content)
    assert len(obs) == 2
    assert [(o.var, o.kind, o.source_kind, o.default_repr, o.detail, o.source_ref) for o in obs] == [
        ("", "unknown_dynamic", "shell", "", "${!DYN_NAME}", "scripts/dyn.sh:1"),
        ("", "unknown_dynamic", "shell", "", "${!PREFIX_*}", "scripts/dyn.sh:2"),
    ]


def test_shell_skips_comments_and_builtins() -> None:
    content = (
        "# full-line comment $COMMENT_VAR ${COMMENT_DEF:-1}\n"
        "   # indented comment export COMMENT_EXP=1\n"
        "\n"
        'echo "$PATH" "${HOME}" "${USER:-root}" "${TMPDIR:?missing}"\n'
        "export SHELL=/bin/bash\n"
        "export LC_ALL=C\n"
        'export REAL_NOTE="keep # hash" # ignore $TRAILING_VAR\n'
        "export DOC_URL=https://example.com#anchor # ignore ${TRAILING_DEF:-x}\n"
        'echo "$REAL_VAR" # trailing $IGNORED_AFTER_HASH\n'
    )
    obs = extract_env_from_shell("scripts/clean.sh", "core", content)
    got = [(o.var, o.default_repr, o.source_ref, o.kind) for o in obs]
    assert got == [
        ("REAL_NOTE", "'keep # hash'", "scripts/clean.sh:7", "declaration"),
        ("DOC_URL", "'https://example.com#anchor'", "scripts/clean.sh:8", "declaration"),
        ("REAL_VAR", UNSET_SENTINEL, "scripts/clean.sh:9", "reference"),
    ]


def test_shell_filters_pure_local_variables() -> None:
    content = (
        "#!/usr/bin/env bash\n"
        "PORT=8019\n"
        "  local TMP_TAG=abc\n"
        "MODEL=${JUDGE1_MODEL:-}\n"
        "BIND_PORT=${BIND_PORT_OVERRIDE:-8080}\n"
        'echo "$PORT" "${PORT:-9999}" "$TMP_TAG" "$MODEL" "$BIND_PORT"\n'
    )
    obs = extract_env_from_shell("scripts/local.sh", "core", content)
    got = [(o.var, o.default_repr, o.source_ref, o.kind) for o in obs]
    assert got == [
        ("JUDGE1_MODEL", "''", "scripts/local.sh:4", "reference"),
        ("BIND_PORT_OVERRIDE", "'8080'", "scripts/local.sh:5", "reference"),
    ]


def test_shell_keeps_self_defaulting_and_exported_variables() -> None:
    content = (
        'ZHIYI_LLAMA_BIN="${ZHIYI_LLAMA_BIN:-llama-server}"\n'
        "WEB_BROWSER_PORT=${WEB_BROWSER_PORT:-19321}\n"
        "SERVICE_HOST=127.0.0.1\n"
        "export SERVICE_HOST\n"
        "CACHE_DIR=/tmp/cache\n"
        "export CACHE_DIR=/var/cache\n"
        'echo "$ZHIYI_LLAMA_BIN" "$WEB_BROWSER_PORT" "$SERVICE_HOST"\n'
    )
    obs = extract_env_from_shell("scripts/keep.sh", "core", content)
    got = [(o.var, o.default_repr, o.source_ref, o.kind) for o in obs]
    assert got == [
        ("ZHIYI_LLAMA_BIN", "'llama-server'", "scripts/keep.sh:1", "reference"),
        ("WEB_BROWSER_PORT", "'19321'", "scripts/keep.sh:2", "reference"),
        ("CACHE_DIR", "'/var/cache'", "scripts/keep.sh:6", "declaration"),
        ("ZHIYI_LLAMA_BIN", UNSET_SENTINEL, "scripts/keep.sh:7", "reference"),
        ("WEB_BROWSER_PORT", UNSET_SENTINEL, "scripts/keep.sh:7", "reference"),
        ("SERVICE_HOST", UNSET_SENTINEL, "scripts/keep.sh:7", "reference"),
    ]


# ---------------------------------------------------------------------------
# 6. Signal Building: References, Unknowns, Conflicts, <UNSET>, Cross-Source
# ---------------------------------------------------------------------------


def test_build_signals_empty_observations() -> None:
    assert build_env_signals(()) == ()


def test_build_signals_unknowns_and_references() -> None:
    py_obs = extract_env_from_python(
        "src/app.py",
        "core",
        "import os\nx = os.getenv('APP_ENV', 'prod')\ny = os.getenv(dyn_key)\n",
    )
    dot_obs = extract_env_from_dotenv(".env", "core", "APP_ENV=prod\n")
    signals = build_env_signals(py_obs + dot_obs)

    unknowns = [s for s in signals if s.subcategory == "env_vars.unknowns"]
    refs = [s for s in signals if s.subcategory == "env_vars.references"]
    conflicts = [s for s in signals if s.subcategory == "env_vars.conflicts"]

    assert len(unknowns) == 1
    assert unknowns[0].category == "env_vars"
    assert unknowns[0].status == "unknown"
    assert unknowns[0].scope == "core"
    assert unknowns[0].source_ref == "src/app.py:3"
    assert unknowns[0].data["kind"] == "unknown_dynamic"

    assert len(refs) == 1
    assert refs[0].category == "env_vars"
    assert refs[0].status == "verified"
    assert refs[0].scope == "core"
    assert refs[0].data == {
        "var": "APP_ENV",
        "locations": [".env:1", "src/app.py:2"],
        "defaults": ["'prod'"],
        "source_kinds": ["dotenv", "python"],
    }
    assert conflicts == []


def test_build_signals_within_scope_conflict_and_unset_exclusion() -> None:
    docker_obs = extract_env_from_dockerfile(
        "Dockerfile",
        "core",
        "ARG ONLY_ONE_CONCRETE\nENV ONLY_ONE_CONCRETE=ok\nARG CONFLICT_VAR\nENV CONFLICT_VAR=a\n",
    )
    py_obs = extract_env_from_python(
        "src/cfg.py",
        "core",
        "import os\nx = os.getenv('CONFLICT_VAR', 'b')\n",
    )
    signals = build_env_signals(docker_obs + py_obs)
    conflicts = [s for s in signals if s.subcategory == "env_vars.conflicts"]

    assert len(conflicts) == 1
    c = conflicts[0]
    assert c.status == "conflict"
    assert c.scope == "core"
    assert c.data["var"] == "CONFLICT_VAR"
    assert c.data["kind"] == "within_scope"
    assert c.data["defaults"] == ["'a'", "'b'"]
    assert UNSET_SENTINEL not in c.data["defaults"]
    assert c.data["locations"] == ["Dockerfile:3", "Dockerfile:4", "src/cfg.py:2"]


def test_build_signals_core_vs_tests_conflict() -> None:
    core_obs = extract_env_from_python(
        "src/db.py",
        "core",
        "import os\nDB = os.getenv('DB_URL', 'postgres://prod')\nSAME = os.getenv('SAME_VAR', '1')\n",
    )
    tests_obs = extract_env_from_python(
        "tests/conftest.py",
        "tests",
        "import os\nDB = os.getenv('DB_URL', 'sqlite:///:memory:')\nSAME = os.getenv('SAME_VAR', '1')\n",
    )
    examples_obs = extract_env_from_dotenv(".env.example", "examples", "DB_URL=postgres://example\n")

    signals = build_env_signals(core_obs + tests_obs + examples_obs)
    cross = [
        s
        for s in signals
        if s.subcategory == "env_vars.conflicts" and s.data.get("kind") == "core_vs_tests"
    ]
    assert len(cross) == 1
    c = cross[0]
    assert c.scope == "core"
    assert c.status == "conflict"
    assert c.data == {
        "var": "DB_URL",
        "kind": "core_vs_tests",
        "core_defaults": ["'postgres://prod'"],
        "tests_defaults": ["'sqlite:///:memory:'"],
        "core_locations": ["src/db.py:2"],
        "tests_locations": ["tests/conftest.py:2"],
    }


def test_build_signals_core_unset_only_does_not_conflict_with_tests() -> None:
    core_obs = extract_env_from_dockerfile("Dockerfile", "core", "ARG BUILD_FLAG\n")
    tests_obs = extract_env_from_dotenv("tests/.env", "tests", "BUILD_FLAG=1\n")
    signals = build_env_signals(core_obs + tests_obs)
    conflicts = [s for s in signals if s.subcategory == "env_vars.conflicts"]
    assert conflicts == []


def test_build_signals_shell_and_python_within_scope_collision() -> None:
    sh_obs = extract_env_from_shell(
        "scripts/start.sh",
        "core",
        'PORT="${APP_PORT:-9090}"\nexport SHARED_OK=yes\necho "${!DYN_KEY}"\n',
    )
    py_obs = extract_env_from_python(
        "src/server.py",
        "core",
        "import os\np = os.getenv('APP_PORT', '8080')\ns = os.getenv('SHARED_OK', 'yes')\n",
    )
    signals = build_env_signals(sh_obs + py_obs)

    unknowns = [s for s in signals if s.subcategory == "env_vars.unknowns"]
    refs = {s.data["var"]: s for s in signals if s.subcategory == "env_vars.references"}
    conflicts = [s for s in signals if s.subcategory == "env_vars.conflicts"]

    assert len(unknowns) == 1
    assert unknowns[0].data["source_kind"] == "shell"
    assert unknowns[0].data["kind"] == "unknown_dynamic"
    assert unknowns[0].data["detail"] == "${!DYN_KEY}"

    assert refs["APP_PORT"].data["source_kinds"] == ["python", "shell"]
    assert refs["SHARED_OK"].data["source_kinds"] == ["python", "shell"]

    assert len(conflicts) == 1
    c = conflicts[0]
    assert c.scope == "core"
    assert c.status == "conflict"
    assert c.data == {
        "var": "APP_PORT",
        "kind": "within_scope",
        "defaults": ["'8080'", "'9090'"],
        "locations": ["scripts/start.sh:1", "src/server.py:2"],
    }


def test_build_signals_shell_and_python_core_vs_tests_collision() -> None:
    sh_obs = extract_env_from_shell("scripts/deploy.sh", "core", 'echo "${API_MODE:-prod}"\n')
    py_obs = extract_env_from_python(
        "tests/test_deploy.py",
        "tests",
        "import os\nm = os.getenv('API_MODE', 'mock')\n",
    )
    signals = build_env_signals(sh_obs + py_obs)
    cross = [
        s
        for s in signals
        if s.subcategory == "env_vars.conflicts" and s.data.get("kind") == "core_vs_tests"
    ]
    assert len(cross) == 1
    assert cross[0].data == {
        "var": "API_MODE",
        "kind": "core_vs_tests",
        "core_defaults": ["'prod'"],
        "tests_defaults": ["'mock'"],
        "core_locations": ["scripts/deploy.sh:1"],
        "tests_locations": ["tests/test_deploy.py:2"],
    }


def test_build_signals_shell_bare_read_with_default_no_false_conflict() -> None:
    sh_obs = extract_env_from_shell(
        "scripts/boot.sh",
        "core",
        'APP_HOST="${APP_HOST:-127.0.0.1}"\necho "$APP_HOST" "${APP_HOST}"\n',
    )
    py_obs = extract_env_from_python(
        "src/boot.py",
        "core",
        "import os\nh = os.getenv('APP_HOST', '127.0.0.1')\n",
    )
    signals = build_env_signals(sh_obs + py_obs)
    refs = [s for s in signals if s.subcategory == "env_vars.references"]
    conflicts = [s for s in signals if s.subcategory == "env_vars.conflicts"]

    assert len(refs) == 1
    assert refs[0].data == {
        "var": "APP_HOST",
        "locations": ["scripts/boot.sh:1", "scripts/boot.sh:2", "src/boot.py:2"],
        "defaults": ["'127.0.0.1'", UNSET_SENTINEL],
        "source_kinds": ["python", "shell"],
    }
    assert conflicts == []


def test_build_signals_shell_explicit_default_vs_python_default_still_conflicts() -> None:
    sh_core = extract_env_from_shell(
        "scripts/run.sh",
        "core",
        'echo "${APP_MODE:-a}" "$APP_MODE" "$BARE_ONLY"\n',
    )
    py_core = extract_env_from_python(
        "src/run.py",
        "core",
        "import os\nm = os.getenv('APP_MODE', 'b')\n",
    )
    py_tests = extract_env_from_python(
        "tests/test_run.py",
        "tests",
        "import os\nb = os.getenv('BARE_ONLY', 'x')\n",
    )
    signals = build_env_signals(sh_core + py_core + py_tests)
    conflicts = [s for s in signals if s.subcategory == "env_vars.conflicts"]

    assert len(conflicts) == 1
    c = conflicts[0]
    assert c.scope == "core"
    assert c.status == "conflict"
    assert c.data == {
        "var": "APP_MODE",
        "kind": "within_scope",
        "defaults": ["'a'", "'b'"],
        "locations": ["scripts/run.sh:1", "src/run.py:2"],
    }


def test_build_signals_dotenv_example_blank_vs_python_getenv_no_conflict() -> None:
    dot_obs = extract_env_from_dotenv(".env.example", "core", "GITHUB_TOKEN=\n")
    py_obs = extract_env_from_python(
        "src/github.py",
        "core",
        'import os\ntok = os.getenv("GITHUB_TOKEN")\n',
    )
    signals = build_env_signals(dot_obs + py_obs)
    refs = [s for s in signals if s.subcategory == "env_vars.references"]
    conflicts = [s for s in signals if s.subcategory == "env_vars.conflicts"]

    assert len(refs) == 1
    assert refs[0].data == {
        "var": "GITHUB_TOKEN",
        "locations": [".env.example:1", "src/github.py:2"],
        "defaults": [UNSET_SENTINEL, "None"],
        "source_kinds": ["dotenv", "python"],
    }
    assert conflicts == []


def test_build_signals_dotenv_example_nonempty_vs_python_default_still_conflicts() -> None:
    dot_obs = extract_env_from_dotenv(".env.example", "core", "PORT=8080\n")
    py_obs = extract_env_from_python(
        "src/server.py",
        "core",
        'import os\nport = os.getenv("PORT", "9000")\n',
    )
    signals = build_env_signals(dot_obs + py_obs)
    conflicts = [s for s in signals if s.subcategory == "env_vars.conflicts"]

    assert len(conflicts) == 1
    c = conflicts[0]
    assert c.scope == "core"
    assert c.status == "conflict"
    assert c.data == {
        "var": "PORT",
        "kind": "within_scope",
        "defaults": ["'8080'", "'9000'"],
        "locations": [".env.example:1", "src/server.py:2"],
    }


# ---------------------------------------------------------------------------
# 7. Fail-Closed ValueError Contracts
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad_path",
    [
        "",
        "   ",
        " src/app.py",
        "src/app.py ",
        "/abs/path.py",
        "trailing/",
        "win\\path.py",
        "../escape.py",
        "a/../b.py",
        "a//b.py",
        None,
        123,
    ],
)
def test_extractors_reject_invalid_rel_path(bad_path: object) -> None:
    for fn in (
        extract_env_from_python,
        extract_env_from_dotenv,
        extract_env_from_dockerfile,
        extract_env_from_shell,
    ):
        with pytest.raises(ValueError):
            fn(bad_path, "core", "")  # type: ignore[arg-type]


@pytest.mark.parametrize("bad_scope", ["ignored", "", "CORE", "prod", None, 42])
def test_extractors_reject_invalid_scope(bad_scope: object) -> None:
    for fn in (
        extract_env_from_python,
        extract_env_from_dotenv,
        extract_env_from_dockerfile,
        extract_env_from_shell,
    ):
        with pytest.raises(ValueError):
            fn("app.py", bad_scope, "")  # type: ignore[arg-type]


@pytest.mark.parametrize("bad_content", [None, b"KEY=1", 123, ["line"]])
def test_extractors_reject_non_str_content(bad_content: object) -> None:
    for fn in (
        extract_env_from_python,
        extract_env_from_dotenv,
        extract_env_from_dockerfile,
        extract_env_from_shell,
    ):
        with pytest.raises(ValueError):
            fn("app.py", "core", bad_content)  # type: ignore[arg-type]


def test_build_env_signals_rejects_invalid_observations() -> None:
    with pytest.raises(ValueError):
        build_env_signals([])  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        build_env_signals(None)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        build_env_signals(("not_an_observation",))  # type: ignore[arg-type]

    bad_scope_obs = EnvObservation(
        var="X",
        scope="ignored",
        source_ref="a.py:1",
        source_kind="python",
        kind="reference",
        default_repr="'1'",
        detail="",
    )
    with pytest.raises(ValueError):
        build_env_signals((bad_scope_obs,))

    bad_kind_obs = EnvObservation(
        var="X",
        scope="core",
        source_ref="a.py:1",
        source_kind="python",
        kind="bogus_kind",
        default_repr="'1'",
        detail="",
    )
    with pytest.raises(ValueError):
        build_env_signals((bad_kind_obs,))
