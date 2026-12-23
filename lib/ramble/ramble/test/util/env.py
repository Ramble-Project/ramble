# Copyright 2022-2026 The Ramble Authors
#
# Licensed under the Apache License, Version 2.0 <LICENSE-APACHE or
# https://www.apache.org/licenses/LICENSE-2.0> or the MIT license
# <LICENSE-MIT or https://opensource.org/licenses/MIT>, at your
# option. This file may not be copied, modified, or distributed
# except according to those terms.
"""Perform tests of the util/env functions"""

import subprocess

import pytest

import ramble.util.env
from ramble.expander import Expander
from ramble.util.env import (
    AppendFlagsEnv,
    AppendPath,
    EnvironmentModifications,
    EnvModifier,
    PrependPath,
    RambleEnvModifications,
    SetEnv,
    UnsetEnv,
    cmd_quote,
)


def test_env_var_set_command_gen(mutable_mock_apps_repo):
    tests = {"var1": "val1", "var2": "val2", "{test_exp}": "bar"}

    answer = ["export var1=val1;", "export var2=val2;", "export foo=bar;"]

    exp_vars = {"test_exp": "foo"}

    expander = Expander(exp_vars, None)

    out_cmds, _ = ramble.util.env.action_funcs["set"](tests, expander, set())
    for cmd in answer:
        assert cmd in out_cmds


def test_env_var_append_command_gen(mutable_mock_apps_repo):
    tests = [
        {
            "var-separator": ",",
            "vars": {"var1": "val1", "var2": "val2", "{test_exp}": "bar"},
            "paths": {"path1": "path1", "path2": "path2"},
        },
        {
            "var-separator": ",",
            "vars": {"var1": "val2", "var2": "val1"},
        },
    ]

    answer = [
        'export var1="${var1},val1,val2";',
        'export var2="${var2},val2,val1";',
        'export foo="${foo},bar";',
        'export path1="${path1}:path1";',
        'export path2="${path2}:path2";',
    ]

    exp_vars = {"test_exp": "foo"}
    expander = Expander(exp_vars, None)

    var_set = {"existing"}
    out_cmds, returned_set = ramble.util.env.action_funcs["append"](tests, expander, var_set)
    assert var_set == {"existing"}
    assert returned_set == {"existing"}
    for cmd in answer:
        assert cmd in out_cmds


def test_env_var_prepend_command_gen(mutable_mock_apps_repo):
    tests = [
        {
            "var-separator": ":",
            "paths": {"path1": "path1", "path2": "path2", "{test_exp}": "bar"},
        },
        {"paths": {"path1": "path2", "path2": "path1", "{test_exp}": "bar"}},
    ]

    answer = [
        'export path1="path2:path1:${path1}";',
        'export path2="path1:path2:${path2}";',
        'export foo="bar:bar:${foo}";',
    ]

    exp_vars = {"test_exp": "foo"}

    expander = Expander(exp_vars, None)

    var_set = {"existing"}
    out_cmds, returned_set = ramble.util.env.action_funcs["prepend"](tests, expander, var_set)
    assert var_set == {"existing"}
    assert returned_set == {"existing"}
    for cmd in answer:
        assert cmd in out_cmds


def test_env_var_unset_command_gen(mutable_mock_apps_repo):
    tests = ["var1", "var2", "{test_exp}"]

    answer = ["unset var1;", "unset var2;", "unset foo;"]

    exp_vars = {"test_exp": "foo"}

    expander = Expander(exp_vars, None)

    out_cmds, _ = ramble.util.env.action_funcs["unset"](tests, expander, set())
    for cmd in answer:
        assert cmd in out_cmds


def test_env_var_set_then_append_and_prepend(mutable_mock_apps_repo):
    expander = Expander({"test_exp": "foo"}, None)
    var_set = set()

    set_cmds, var_set = ramble.util.env.action_funcs["set"](
        {"var1": "initial_val", "path1": "/initial/path"}, expander, var_set
    )
    assert "export var1=initial_val;" in set_cmds
    assert "export path1=/initial/path;" in set_cmds
    assert var_set == {"var1", "path1"}

    append_cmds, var_set = ramble.util.env.action_funcs["append"](
        [
            {
                "var-separator": ",",
                "vars": {"var1": "appended_val"},
                "paths": {"path1": "/appended/path"},
            }
        ],
        expander,
        var_set,
    )
    assert 'export var1="${var1},appended_val";' in append_cmds
    assert 'export path1="${path1}:/appended/path";' in append_cmds

    prepend_cmds, var_set = ramble.util.env.action_funcs["prepend"](
        [{"paths": {"path1": "/prepended/path"}}],
        expander,
        var_set,
    )
    assert 'export path1="/prepended/path:${path1}";' in prepend_cmds


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("", '""'),
        ("plain_value", "plain_value"),
        ("/a/b:c@d%e+f=g,h.i-j", "/a/b:c@d%e+f=g,h.i-j"),
        ("hello world", '"hello world"'),
        ("${PATH}:/opt/bin", '"${PATH}:/opt/bin"'),
        ('say "hi"', '"say \\"hi\\""'),
    ],
)
def test_cmd_quote(raw, expected):
    assert cmd_quote(raw) == expected


def test_modifier_classes_execute_and_equality():
    base = EnvModifier("FOO", "bar")
    with pytest.raises(NotImplementedError):
        base.execute({})
    assert "EnvModifier" in repr(base)

    assert SetEnv("A", "1") == SetEnv("A", "1")
    assert SetEnv("A", "1") != SetEnv("A", "2")
    assert SetEnv("A", None) != UnsetEnv("A")
    assert UnsetEnv("A") == UnsetEnv("A")

    env = {"KEEP": "yes", "DROP": "bye"}
    SetEnv("NUM", 42).execute(env)
    UnsetEnv("DROP").execute(env)
    UnsetEnv("MISSING").execute(env)
    AppendFlagsEnv("CFLAGS", "-O2").execute(env)
    AppendFlagsEnv("CFLAGS", "-Wall").execute(env)
    AppendFlagsEnv("CSV", "a", separator=",").execute(env)
    AppendFlagsEnv("CSV", "b", separator=",").execute(env)
    AppendPath("PATH", "/usr/bin/").execute(env)
    AppendPath("PATH", "/opt/bin/../local/bin").execute(env)
    PrependPath("PATH", "/first/bin/").execute(env)

    assert env == {
        "KEEP": "yes",
        "NUM": "42",
        "CFLAGS": "-O2 -Wall",
        "CSV": "a,b",
        "PATH": "/first/bin:/usr/bin:/opt/local/bin",
    }


def test_environment_modifications_collection_and_alias():
    assert RambleEnvModifications is EnvironmentModifications

    mods = EnvironmentModifications()
    assert not mods
    assert len(mods) == 0

    mods.set("A", "1")
    mods.unset("B")
    mods.append_flags("FLAGS", "-g")
    mods.append_path("PATH", "/opt/bin")
    mods.prepend_path("PATH", "/first/bin")

    assert bool(mods) is True
    assert len(mods) == 5
    assert next(iter(mods)) == SetEnv("A", "1")

    # Copy constructor and extend
    copied = EnvironmentModifications(mods)
    assert list(copied) == list(mods)
    copied.extend(mods)
    assert len(copied) == 10

    with pytest.raises(TypeError):
        mods.extend(["not", "an", "envmod"])  # type: ignore[arg-type]

    # is_unset checks the final recorded action
    assert mods.is_unset("B") is True
    assert mods.is_unset("A") is False
    assert mods.is_unset("UNKNOWN") is False
    mods.set("B", "restored")
    assert mods.is_unset("B") is False
    mods.unset("A")
    assert mods.is_unset("A") is True

    mods.clear()
    assert not mods
    assert len(mods) == 0


def test_environment_modifications_tracing(monkeypatch):
    mods_untraced = EnvironmentModifications(traced=False)
    mods_untraced.set("X", "1")
    assert "filename" not in next(iter(mods_untraced)).args

    mods_traced = EnvironmentModifications(traced=True)
    mods_traced.set("X", "1")
    args = next(iter(mods_traced)).args
    assert args["filename"].endswith("env.py")
    assert isinstance(args["lineno"], int)
    assert "mods_traced.set" in args["context"]

    # Module-level tracing_enabled flag controls default
    monkeypatch.setattr(ramble.util.env, "tracing_enabled", True)
    mods_global = EnvironmentModifications()
    assert mods_global.traced is True
    mods_global.unset("X")
    assert "filename" in next(iter(mods_global)).args


def test_apply_modifications_in_place_and_reusable(monkeypatch):
    mods = EnvironmentModifications()
    mods.set("FOO", "bar")
    mods.prepend_path("MYPATH", "/new")
    mods.unset("REMOVE_ME")

    env1 = {"MYPATH": "/old", "REMOVE_ME": "1"}
    mods.apply_modifications(env1)
    assert env1 == {"FOO": "bar", "MYPATH": "/new:/old"}

    # Applying does not clear modifications, so cached instances can be reused
    assert len(mods) == 3
    env2 = {"MYPATH": "/other"}
    mods.apply_modifications(env2)
    assert env2 == {"FOO": "bar", "MYPATH": "/new:/other"}

    # Default env=None modifies os.environ in place
    monkeypatch.setenv("RAMBLE_TEST_ENV_APPLY", "before")
    os_mods = EnvironmentModifications()
    os_mods.set("RAMBLE_TEST_ENV_APPLY", "after")
    os_mods.apply_modifications()
    assert ramble.util.env.os.environ["RAMBLE_TEST_ENV_APPLY"] == "after"


@pytest.mark.parametrize(
    "shell,expected_set,expected_unset",
    [
        ("sh", 'export FOO="a b";\n', "unset DROP;\n"),
        ("bash", 'export FOO="a b";\n', "unset DROP;\n"),
        ("csh", 'setenv FOO "a b";\n', "unsetenv DROP;\n"),
        ("tcsh", 'setenv FOO "a b";\n', "unsetenv DROP;\n"),
        ("fish", 'set -gx FOO "a b";\n', "set -e DROP;\n"),
        ("bat", 'set "FOO=a b"\n', 'set "DROP="\n'),
    ],
)
def test_shell_modifications_shells(shell, expected_set, expected_unset):
    mods = EnvironmentModifications()
    mods.set("FOO", "a b")
    mods.unset("DROP")
    mods.set("SAME", "unchanged")

    base_env = {"DROP": "old", "SAME": "unchanged"}
    out = mods.shell_modifications(shell=shell, explicit=False, env=base_env)
    assert expected_set in out
    assert expected_unset in out
    assert "SAME" not in out

    out_explicit = mods.shell_modifications(shell=shell, explicit=True, env=base_env)
    assert "SAME" in out_explicit


def test_shell_modifications_manpath_and_invalid_shell():
    mods = EnvironmentModifications()
    mods.prepend_path("MANPATH", "/opt/man")
    out = mods.shell_modifications(shell="sh", env={"MANPATH": "/usr/share/man"})
    assert out == "export MANPATH=/opt/man:/usr/share/man:;\n"

    # Already ends with ':' -> do not duplicate trailing colon
    out_trailing = mods.shell_modifications(shell="sh", env={"MANPATH": "/usr/share/man:"})
    assert out_trailing == "export MANPATH=/opt/man:/usr/share/man:;\n"

    # Unmodified MANPATH in env is not emitted
    other = EnvironmentModifications()
    other.set("FOO", "bar")
    out_other = other.shell_modifications(shell="sh", env={"MANPATH": "/usr/share/man"})
    assert out_other == "export FOO=bar;\n"

    with pytest.raises(ValueError, match="Unsupported shell"):
        other.shell_modifications(shell="powershell")


def test_from_environment_diff():
    before = {
        "UNCHANGED": "same",
        "CHANGED": "old",
        "REMOVED": "gone",
        "PATH": "/usr/bin:/bin",
        "REWRITTEN_PATH": "/a:/b:/c",
        "SEMI_PATH": "/one;/two",
    }
    after = {
        "UNCHANGED": "same",
        "CHANGED": "new",
        "ADDED": "hello",
        "ADDED_PATH": "/p1:/p2",
        "EMPTY_PATH": "",
        "API_URL": "https://example.com:8443/v1",
        "PATH": "/opt/bin:/usr/bin:/bin:/extra/bin",
        "REWRITTEN_PATH": "/a:/c",
        "SEMI_PATH": "/zero;/one;/two;/three",
    }

    diff = EnvironmentModifications.from_environment_diff(before, after)
    by_name = diff.group_by_name()

    assert "UNCHANGED" not in by_name
    assert by_name["CHANGED"] == [SetEnv("CHANGED", "new")]
    assert by_name["ADDED"] == [SetEnv("ADDED", "hello")]
    assert by_name["EMPTY_PATH"] == [SetEnv("EMPTY_PATH", "")]
    assert by_name["API_URL"] == [SetEnv("API_URL", "https://example.com:8443/v1")]
    assert by_name["REMOVED"] == [UnsetEnv("REMOVED")]
    assert by_name["ADDED_PATH"] == [
        PrependPath("ADDED_PATH", "/p2", separator=":"),
        PrependPath("ADDED_PATH", "/p1", separator=":"),
    ]
    assert by_name["PATH"] == [
        AppendPath("PATH", "/extra/bin", separator=":"),
        PrependPath("PATH", "/opt/bin", separator=":"),
    ]
    assert by_name["REWRITTEN_PATH"] == [SetEnv("REWRITTEN_PATH", "/a:/c")]
    assert by_name["SEMI_PATH"] == [
        AppendPath("SEMI_PATH", "/three", separator=";"),
        PrependPath("SEMI_PATH", "/zero", separator=";"),
    ]

    # Applying diff to `before` reproduces `after` identically
    replayed = dict(before)
    diff.apply_modifications(replayed)
    assert replayed == after


def test_from_environment_diff_clean_and_trailing_colon():
    before = {"PATH": "/usr/bin:/bin"}
    after = {"PATH": "/new:/usr/bin:/new:/bin"}
    diff_clean = EnvironmentModifications.from_environment_diff(before, after, clean=True)
    assert diff_clean.group_by_name()["PATH"] == [PrependPath("PATH", "/new", separator=":")]

    # Trailing colon difference preserved when clean=False
    diff_colon = EnvironmentModifications.from_environment_diff(
        {"MANPATH": "/usr/share/man"}, {"MANPATH": "/usr/share/man:"}, clean=False
    )
    replayed = {"MANPATH": "/usr/share/man"}
    diff_colon.apply_modifications(replayed)
    assert replayed == {"MANPATH": "/usr/share/man:"}


def test_from_sourcing_file(tmp_path):
    script_dir = tmp_path / "dir with spaces"
    script_dir.mkdir()
    script = script_dir / "setup.sh"
    script.write_text(
        "#!/bin/bash\n"
        "echo 'noisy stdout output'\n"
        "echo 'noisy stderr output' >&2\n"
        'export RAMBLE_SOURCED_VAR="hello $1"\n'
        'export PATH="/opt/mytool/bin:$PATH:/opt/mytool/extra"\n'
        "export RAMBLE_IGNORED_VAR=secret\n"
        "export RAMBLE_KEPT_VAR=visible\n"
        "unset RAMBLE_TO_UNSET\n",
        encoding="utf-8",
    )

    base_env = dict(ramble.util.env.os.environ)
    base_env["RAMBLE_TO_UNSET"] = "initial"

    caller_blacklist = ["RAMBLE_(IGNORED|KEPT)_.*"]
    mods = EnvironmentModifications.from_sourcing_file(
        str(script),
        "world",
        env=base_env,
        blacklist=caller_blacklist,
        whitelist=["RAMBLE_KEPT_VAR"],
    )
    # Caller's blacklist must not be mutated in place
    assert caller_blacklist == ["RAMBLE_(IGNORED|KEPT)_.*"]

    by_name = mods.group_by_name()
    assert by_name["RAMBLE_SOURCED_VAR"] == [SetEnv("RAMBLE_SOURCED_VAR", "hello world")]
    assert by_name["RAMBLE_KEPT_VAR"] == [SetEnv("RAMBLE_KEPT_VAR", "visible")]
    assert "RAMBLE_IGNORED_VAR" not in by_name
    assert mods.is_unset("RAMBLE_TO_UNSET") is True

    applied = dict(base_env)
    mods.apply_modifications(applied)
    assert applied["RAMBLE_SOURCED_VAR"] == "hello world"
    assert applied["RAMBLE_KEPT_VAR"] == "visible"
    assert "RAMBLE_TO_UNSET" not in applied
    assert applied["PATH"].startswith("/opt/mytool/bin:")
    assert applied["PATH"].endswith(":/opt/mytool/extra")


def test_from_sourcing_file_errors_and_posix_sh(tmp_path):
    with pytest.raises(RuntimeError, match="non-existing file"):
        EnvironmentModifications.from_sourcing_file(str(tmp_path / "missing.sh"))

    bad_script = tmp_path / "fail.sh"
    bad_script.write_text("return 1\n", encoding="utf-8")
    with pytest.raises(subprocess.CalledProcessError):
        EnvironmentModifications.from_sourcing_file(str(bad_script))

    sh_script = tmp_path / "posix.sh"
    sh_script.write_text("RAMBLE_POSIX_VAR=ok\nexport RAMBLE_POSIX_VAR\n", encoding="utf-8")
    mods = EnvironmentModifications.from_sourcing_file(
        str(sh_script), shell="/bin/sh", source_command="."
    )
    env = {}
    mods.apply_modifications(env)
    assert env["RAMBLE_POSIX_VAR"] == "ok"


def test_action_funcs_other_shells(mutable_mock_apps_repo):
    expander = Expander({}, None)
    cmds, _ = ramble.util.env.action_funcs["set"]({"FOO": "bar"}, expander, set(), shell="fish")
    assert "set -gx FOO bar;" in cmds
    cmds, _ = ramble.util.env.action_funcs["unset"](["FOO"], expander, set(), shell="tcsh")
    assert "unsetenv FOO;" in cmds
    cmds, _ = ramble.util.env.action_funcs["set"]({"FOO": "bar"}, expander, set(), shell="bash")
    assert "export FOO=bar;" in cmds


def test_path_modifier_ignores_empty_and_none():
    env = {"PATH": "/usr/bin"}
    for cls in (AppendPath, PrependPath):
        for val in ("", None):
            cls("PATH", val).execute(env)
            cls("UNSET_PATH", val).execute(env)
    assert env == {"PATH": "/usr/bin"}

    PrependPath("PATH", ".").execute(env)
    assert env == {"PATH": ".:/usr/bin"}


def test_from_environment_diff_windows_paths(monkeypatch):
    monkeypatch.setattr(ramble.util.env.sys, "platform", "win32")
    monkeypatch.setattr(ramble.util.env.os, "pathsep", ";")

    before = {"PATH": r"C:\Windows\System32"}
    after = {
        "APP_DIR": r"C:\Program Files\App",
        "SINGLE_PATH": r"C:\bin",
        "MULTI_PATH": r"C:\a;D:\b",
        "PATH": r"C:\Windows\System32;D:\tools\bin",
    }

    by_name = EnvironmentModifications.from_environment_diff(before, after).group_by_name()
    assert by_name["APP_DIR"] == [SetEnv("APP_DIR", r"C:\Program Files\App")]
    assert by_name["SINGLE_PATH"] == [PrependPath("SINGLE_PATH", r"C:\bin", separator=";")]
    assert by_name["MULTI_PATH"] == [
        PrependPath("MULTI_PATH", r"D:\b", separator=";"),
        PrependPath("MULTI_PATH", r"C:\a", separator=";"),
    ]
    assert by_name["PATH"] == [AppendPath("PATH", r"D:\tools\bin", separator=";")]


def test_sanitize_environment_regex_metacharacters():
    env = {
        "VAR_1": "drop",
        "VAR_KEEP": "keep",
        "VAR_": "keep",
        "DOT_axb": "drop",
        "DOT_ab": "keep",
        "NUM_5": "drop",
        "NUM_a": "keep",
        "PLAIN": "drop",
        "PLAIN_EXTRA": "keep",
        "MODULES_HOME": "drop",
    }
    sanitized = ramble.util.env._sanitize_environment(
        env,
        blacklist=[r"VAR_.+", r"DOT_a.b", r"NUM_\d", "PLAIN", "MODULES_(.*)"],
        whitelist=[r"VAR_KEEP"],
    )
    assert sanitized == {
        "VAR_KEEP": "keep",
        "VAR_": "keep",
        "DOT_ab": "keep",
        "NUM_a": "keep",
        "PLAIN_EXTRA": "keep",
    }
