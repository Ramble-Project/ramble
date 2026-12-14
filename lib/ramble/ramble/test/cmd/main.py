# Copyright 2022-2026 The Ramble Authors
#
# Licensed under the Apache License, Version 2.0 <LICENSE-APACHE or
# https://www.apache.org/licenses/LICENSE-2.0> or the MIT license
# <LICENSE-MIT or https://opensource.org/licenses/MIT>, at your
# option. This file may not be copied, modified, or distributed
# except according to those terms.

import os
import signal

import pytest

import ramble
import ramble.error
import ramble.main
import ramble.paths

pytestmark = pytest.mark.usefixtures("mutable_config", "workspace_deactivate")


def test_unknown_global_argument_is_rejected(capsys):
    ret = ramble.main.main(argv=["--madeuparg", "workspace", "list"])

    captured = capsys.readouterr()
    assert ret == 1
    assert "unrecognized arguments: --madeuparg" in captured.err


def test_command_argument_before_command_is_rejected(capsys):
    ret = ramble.main.main(argv=["--dry-run", "workspace", "list"])

    captured = capsys.readouterr()
    assert ret == 1
    assert "unrecognized arguments: --dry-run" in captured.err


@pytest.mark.parametrize("flag", ["-V", "--version"])
def test_global_version(flag, capsys):
    ret = ramble.main.main(argv=[flag])
    captured = capsys.readouterr()
    assert ret == 0
    assert str(ramble.ramble_version) in captured.out


def test_pyproject_version_matches_ramble_version():
    pyprojecttoml = pytest.importorskip("setuptools.config.pyprojecttoml")

    pyproject_path = os.path.join(ramble.paths.prefix, "pyproject.toml")
    raw_config = pyprojecttoml.load_file(pyproject_path)
    config = pyprojecttoml.expand_configuration(raw_config, root_dir=ramble.paths.prefix)

    assert config["project"]["version"] == ramble.ramble_version


@pytest.mark.parametrize("flag", ["-h", "--help"])
def test_global_help(flag, capsys):
    ret = ramble.main.main(argv=[flag])
    captured = capsys.readouterr()
    assert ret == 0
    assert "A flexible benchmark experiment manager" in captured.out


@pytest.mark.parametrize("flag", ["-H", "--all-help"])
def test_global_all_help(flag, capsys):
    ret = ramble.main.main(argv=[flag])
    captured = capsys.readouterr()
    assert ret == 0
    assert "Complete list of ramble commands:" in captured.out


def test_global_config_var(capsys):
    ret = ramble.main.main(argv=["-c", "config:debug:true", "help"])
    captured = capsys.readouterr()
    assert ret == 0
    assert "A flexible benchmark experiment manager" in captured.out


def test_global_config_scope(tmpdir, capsys):
    ret = ramble.main.main(argv=["-C", str(tmpdir), "help"])
    captured = capsys.readouterr()
    assert ret == 0
    assert "A flexible benchmark experiment manager" in captured.out


def test_keyboard_interrupt_exit_code(monkeypatch, capsys):
    def mock_invoke(*args, **kwargs):
        raise KeyboardInterrupt()

    monkeypatch.setattr(ramble.main, "_invoke_command", mock_invoke)
    ret = ramble.main.main(argv=["workspace", "list"])
    captured = capsys.readouterr()
    assert ret == ramble.main.POSIX_SIGNAL_EXIT_OFFSET + signal.SIGINT.value
    assert "Keyboard interrupt." in captured.err


def test_ramble_error_debug(monkeypatch, capsys):
    monkeypatch.setattr(ramble.error, "debug", True)

    def mock_invoke(*args, **kwargs):
        raise ramble.error.RambleError("test error", long_message="detailed info")

    monkeypatch.setattr(ramble.main, "_invoke_command", mock_invoke)
    with pytest.raises(SystemExit) as exc_info:
        ramble.main.main(argv=["workspace", "list"])
    assert exc_info.value.code == 1
    captured = capsys.readouterr()
    assert "test error" in captured.err
    assert "detailed info" in captured.err


@pytest.mark.parametrize("flag", [["--profile"], ["--sorted-profile", "time"]])
def test_profile_preserves_exit_code(flag, monkeypatch, capsys):
    monkeypatch.setattr(ramble.main, "_invoke_command", lambda *args, **kwargs: 2)
    ret = ramble.main.main(argv=flag + ["workspace", "list"])
    assert ret == 2
