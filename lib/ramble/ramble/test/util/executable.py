# Copyright 2022-2026 The Ramble Authors
#
# Licensed under the Apache License, Version 2.0 <LICENSE-APACHE or
# https://www.apache.org/licenses/LICENSE-2.0> or the MIT license
# <LICENSE-MIT or https://opensource.org/licenses/MIT>, at your
# option. This file may not be copied, modified, or distributed
# except according to those terms.

"""Unit tests for ramble.util.executable."""

import os
import stat
import sys

import pytest

import ramble.error
from ramble.util.executable import (
    CommandExecutable,
    CommandExecutableError,
    CommandNotFoundError,
    Executable,
    PrefixedExecutable,
    ProcessError,
    which,
    which_string,
)


def _make_script(path, body="#!/bin/sh\necho ok\n", executable=True):
    path.write_text(body, encoding="utf-8")
    if executable:
        mode = path.stat().st_mode
        path.chmod(mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


class _DummyEnvMod:
    """Duck-typed EnvironmentModifications stand-in."""

    def __init__(self, updates=None, unsets=()):
        self.updates = updates or {}
        self.unsets = unsets

    def apply_modifications(self, env):
        for key in self.unsets:
            env.pop(key, None)
        env.update(self.updates)


def test_executable_construction_and_properties():
    exe = Executable("/usr/bin/env -u FOO")
    assert exe.exe == ["/usr/bin/env", "-u", "FOO"]
    assert exe.path == "/usr/bin/env"
    assert exe.name == "env"
    assert exe.command == "/usr/bin/env -u FOO"
    assert str(exe) == "/usr/bin/env -u FOO"
    assert repr(exe) == "<exe: ['/usr/bin/env', '-u', 'FOO']>"
    assert exe.returncode is None

    exe.add_default_arg("BAR=1")
    assert exe.command == "/usr/bin/env -u FOO BAR=1"

    other = Executable("/usr/bin/env -u FOO BAR=1")
    assert exe == other
    assert hash(exe) == hash(other)
    assert exe != Executable("/usr/bin/env")
    assert exe != "/usr/bin/env -u FOO BAR=1"


@pytest.mark.parametrize("bad_name", ["", "   "])
def test_executable_empty_name_raises(bad_name):
    with pytest.raises(ProcessError, match="Cannot construct executable"):
        Executable(bad_name)


def test_executable_copy_and_prefixed_executable():
    base_exe = Executable(sys.executable)
    base_exe.add_default_arg("-c")
    base_exe("pass")
    assert base_exe.returncode == 0
    base_copy = base_exe.copy()
    assert type(base_copy) is Executable
    assert base_copy == base_exe
    assert base_copy is not base_exe
    assert base_copy.returncode is None

    exe = PrefixedExecutable(sys.executable)
    assert isinstance(exe, Executable)
    exe.add_default_arg("-c")
    exe.add_default_env("RAMBLE_TEST_VAR", "orig")
    exe("pass")
    assert exe.returncode == 0

    copied = exe.copy()
    assert isinstance(copied, PrefixedExecutable)
    assert copied == exe
    assert copied is not exe
    assert copied.returncode is None

    copied.add_default_prefix("env -i")
    copied.add_default_prefix(None)
    assert copied.exe[:2] == ["env", "-i"]
    assert exe.exe[0] == sys.executable

    copied.add_default_env("RAMBLE_TEST_VAR", "changed")
    assert exe.default_env["RAMBLE_TEST_VAR"] == "orig"


def test_executable_capture_stdout_stderr_and_split(capsys):
    py = Executable(sys.executable)

    out = py(
        "-c", "import sys; sys.stdout.write('out\\n'); sys.stderr.write('err\\n')", output=str
    )
    assert out == "out\n"
    assert py.returncode == 0

    err = py("-c", "import sys; sys.stdout.write('out\\n'); sys.stderr.write('err\\n')", error=str)
    assert err == "err\n"

    both = py(
        "-c",
        "import sys; sys.stdout.write('out\\n'); sys.stderr.write('err\\n')",
        output=str,
        error=str,
    )
    assert both == "out\nerr\n"

    capsys.readouterr()
    split_both = py(
        "-c",
        "import sys; sys.stdout.write('tee-out\\n'); sys.stderr.write('tee-err\\n')",
        output=str.split,
        error=str.split,
    )
    captured = capsys.readouterr()
    assert split_both == "tee-out\ntee-err\n"
    assert captured.out == "tee-out\n"
    assert captured.err == "tee-err\n"


def test_executable_file_streams_and_devnull(tmp_path):
    py = Executable(sys.executable)
    in_file = tmp_path / "in.txt"
    out_file = tmp_path / "out.txt"
    err_file = tmp_path / "err.txt"
    in_file.write_text("hello stdin\n", encoding="utf-8")

    res = py(
        "-c",
        "import sys; d = sys.stdin.read(); sys.stdout.write(d.upper()); sys.stderr.write('e')",
        input=str(in_file),
        output=str(out_file),
        error=err_file,
    )
    assert res is None
    assert out_file.read_text(encoding="utf-8") == "HELLO STDIN\n"
    assert err_file.read_text(encoding="utf-8") == "e"

    # Open file objects and os.devnull work and are not closed prematurely
    with open(in_file, "rb") as fin:
        res2 = py(
            "-c",
            "import sys; print(sys.stdin.read().strip())",
            input=fin,
            output=os.devnull,
            error=os.devnull,
        )
        assert res2 is None
        assert not fin.closed


@pytest.mark.parametrize("bad_input", [str, str.split])
def test_executable_invalid_input_stream(bad_input):
    py = Executable(sys.executable)
    with pytest.raises(ValueError, match="Cannot use `str` as input stream"):
        py("-c", "pass", input=bad_input)


def test_executable_env_precedence_and_duck_typed_envmod():
    py = Executable(sys.executable)
    py.add_default_env("VAR_A", "default_a")
    py.add_default_env("VAR_B", "default_b")

    dumped = {"STALE": "value"}
    out = py(
        "-c",
        "import os; print(os.environ.get('VAR_A'), "
        "os.environ.get('VAR_B'), os.environ.get('VAR_C'))",
        env={"VAR_B": "env_b", "VAR_C": "env_c"},
        extra_env={"VAR_C": "extra_c"},
        output=str,
        _dump_env=dumped,
    )
    assert out == "default_a env_b extra_c\n"
    assert "STALE" not in dumped
    assert dumped["VAR_A"] == "default_a"
    assert dumped["VAR_B"] == "env_b"
    assert dumped["VAR_C"] == "extra_c"

    # Duck-typed EnvironmentModifications works for both env and extra_env
    dumped2 = {}
    out2 = py(
        "-c",
        "import os; print(os.environ.get('VAR_A'), "
        "os.environ.get('MOD_X'), os.environ.get('MOD_Y'))",
        env=_DummyEnvMod(updates={"MOD_X": "from_env"}, unsets=("VAR_A",)),
        extra_env=_DummyEnvMod(updates={"MOD_Y": "from_extra"}),
        output=str,
        _dump_env=dumped2,
    )
    assert out2 == "None from_env from_extra\n"
    assert "VAR_A" not in dumped2
    assert dumped2["MOD_X"] == "from_env"
    assert dumped2["MOD_Y"] == "from_extra"

    # Empty dict extra_env is accepted without error
    out3 = py("-c", "import os; print(os.environ.get('VAR_A'))", extra_env={}, output=str)
    assert out3 == "default_a\n"


def test_executable_error_handling_and_ignore_errors():
    py = Executable(sys.executable)

    with pytest.raises(ProcessError) as exc_info:
        py("-c", "import sys; print('boom'); sys.exit(7)", output=str)
    assert isinstance(exc_info.value, ramble.error.RambleError)
    assert "Command exited with status 7:" in exc_info.value.message
    assert "boom" in (exc_info.value.long_message or "")
    assert py.returncode == 7

    # Error without captured output still raises ProcessError with command line
    with pytest.raises(ProcessError) as exc_no_out:
        py("-c", "import sys; sys.exit(6)")
    assert "Command exited with status 6:" in exc_no_out.value.message
    assert "sys.exit(6)" in (exc_no_out.value.long_message or "")
    assert py.returncode == 6

    # fail_on_error=False suppresses exception and records returncode
    out = py("-c", "import sys; print('soft'); sys.exit(3)", output=str, fail_on_error=False)
    assert out == "soft\n"
    assert py.returncode == 3

    # ignore_errors as single int and as sequence
    py("-c", "import sys; sys.exit(4)", ignore_errors=4)
    assert py.returncode == 4
    py("-c", "import sys; sys.exit(5)", ignore_errors=[2, 5])
    assert py.returncode == 5


def test_executable_ignore_quotes_and_non_utf8_output(capsys):
    py = Executable(sys.executable)
    # Quoted args do not emit any warning; ignore_quotes kwarg is accepted cleanly
    out = py("-c", "import sys; print(sys.argv[1])", "'quoted'", output=str)
    assert out == "'quoted'\n"
    out2 = py("-c", "import sys; print(sys.argv[1])", '"quoted"', output=str, ignore_quotes=True)
    assert out2 == '"quoted"\n'
    captured = capsys.readouterr()
    assert "Quotes aren't needed" not in captured.err

    # Non-UTF-8 output bytes are replaced rather than crashing with UnicodeDecodeError
    bad_utf8 = py("-c", "import sys; sys.stdout.buffer.write(b'ok\\xff\\xfe\\n')", output=str)
    assert bad_utf8 == "ok\ufffd\ufffd\n"


def test_executable_os_error(tmp_path):
    missing = Executable("/nonexistent/ramble_missing_exe_12345")
    with pytest.raises(ProcessError, match="ramble_missing_exe_12345"):
        missing()

    if sys.platform != "win32":
        not_exec = _make_script(tmp_path / "no_exec.sh", executable=False)
        with pytest.raises(ProcessError, match="no_exec.sh"):
            Executable(str(not_exec))()


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX executable bit semantics")
def test_which_and_which_string(tmp_path, monkeypatch):
    bin_a = tmp_path / "bin_a"
    bin_b = tmp_path / "bin with spaces"
    bin_a.mkdir()
    bin_b.mkdir()
    (bin_a / "subdir_named_tool").mkdir()

    tool_a = _make_script(bin_a / "tool_a")
    tool_b = _make_script(bin_b / "tool_b")
    _make_script(bin_a / "not_exec", executable=False)

    # Search with str, list, and Path
    assert which_string("tool_a", path=str(bin_a)) == str(tool_a)
    assert which_string("tool_b", path=[str(bin_a), str(bin_b)]) == str(tool_b)
    assert which_string("tool_a", path=bin_a) == str(tool_a)

    # First matching candidate wins
    assert which_string("missing_tool", "tool_a", "tool_b", path=[bin_a, bin_b]) == str(tool_a)

    # Directories and non-executable files are skipped
    assert which_string("subdir_named_tool", path=bin_a) is None
    assert which_string("not_exec", path=bin_a) is None

    # Explicit relative and absolute paths return abspath
    with monkeypatch.context() as m:
        m.chdir(tmp_path)
        assert which_string(os.path.join("bin_a", "tool_a")) == str(tool_a)
    assert which_string(str(tool_a), path="") == str(tool_a)

    # which() returns PrefixedExecutable and handles spaces in path
    exe_b = which("tool_b", path=bin_b, required=True)
    assert isinstance(exe_b, PrefixedExecutable)
    assert exe_b.path == str(tool_b)
    assert exe_b(output=str) == "ok\n"

    # Missing executable behavior
    assert which("no_such_ramble_tool_xyz", path=bin_a) is None
    with pytest.raises(CommandNotFoundError) as exc_info:
        which("no_such_ramble_tool_xyz", path=bin_a, required=True)
    assert isinstance(exc_info.value, ramble.error.RambleError)
    assert "ramble requires 'no_such_ramble_tool_xyz'" in exc_info.value.message


def test_command_executable():
    ce = CommandExecutable("run", "echo hi", use_mpi=True, variables={"a": "1"})
    assert ce.template == ["echo hi"]
    assert ce.mpi is True
    assert ce == ce.copy()
    assert ce != None  # noqa: E711
    assert "run" in str(ce)

    ce_list = CommandExecutable("multi", ["echo 1", "echo 2"])
    assert ce_list.template == ["echo 1", "echo 2"]
    assert ce != ce_list

    with pytest.raises(CommandExecutableError, match="invalid template type"):
        CommandExecutable("bad", 123)  # type: ignore[arg-type]
