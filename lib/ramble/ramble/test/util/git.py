# Copyright 2022-2026 The Ramble Authors
#
# Licensed under the Apache License, Version 2.0 <LICENSE-APACHE or
# https://www.apache.org/licenses/LICENSE-2.0> or the MIT license
# <LICENSE-MIT or https://opensource.org/licenses/MIT>, at your
# option. This file may not be copied, modified, or distributed
# except according to those terms.

import types

import pytest

import ramble.util.executable as exe
import ramble.util.git as git_util


@pytest.fixture(autouse=True)
def clear_git_cache():
    git_util._find_git.cache_clear()
    yield
    git_util._find_git.cache_clear()


def test_git_under_pytest_adds_protocol_arg(monkeypatch):
    calls = []

    def fake_which(name, required=False):
        calls.append((name, required))
        return exe.PrefixedExecutable("/usr/bin/git")

    monkeypatch.setattr(exe, "which", fake_which)

    git_exe = git_util.git()
    assert git_exe is not None
    assert isinstance(git_exe, exe.PrefixedExecutable)
    assert calls == [("git", False)]
    assert git_exe.exe == ["/usr/bin/git", "-c", "protocol.file.allow=always"]

    # Mutating a returned executable must not pollute the cached template
    git_exe.add_default_arg("--version")
    git_exe.add_default_env("GIT_TEST_VAR", "1")

    # Repeated calls (regardless of required flag) share the cached lookup and return fresh copies
    git_exe_again = git_util.git(required=False)
    assert git_exe_again is not None
    assert git_exe_again is not git_exe
    assert git_exe_again.exe == ["/usr/bin/git", "-c", "protocol.file.allow=always"]
    assert "GIT_TEST_VAR" not in git_exe_again.default_env

    git_exe_required = git_util.git(required=True)
    assert git_exe_required is not git_exe
    assert git_exe_required.exe == ["/usr/bin/git", "-c", "protocol.file.allow=always"]
    assert len(calls) == 1


def test_git_without_pytest_does_not_add_protocol_arg(monkeypatch):
    def fake_which(name, required=False):
        return exe.PrefixedExecutable("/usr/bin/git")

    monkeypatch.setattr(exe, "which", fake_which)
    monkeypatch.setattr(git_util, "sys", types.SimpleNamespace(modules={}))

    git_exe = git_util.git()
    assert git_exe is not None
    assert git_exe.exe == ["/usr/bin/git"]


def test_git_not_found_returns_none(monkeypatch):
    monkeypatch.setattr(exe, "which", lambda name, required=False: None)

    assert git_util.git(required=False) is None


def test_git_required_raises_when_missing_and_does_not_cache_error(monkeypatch):
    found = [False]

    def fake_which(name, required=False):
        if found[0]:
            return exe.PrefixedExecutable("/usr/bin/git")
        return None

    monkeypatch.setattr(exe, "which", fake_which)

    with pytest.raises(exe.CommandNotFoundError, match="git"):
        git_util.git(required=True)

    # Error should not have poisoned the cache if git becomes available later
    found[0] = True
    git_exe = git_util.git(required=True)
    assert git_exe.exe == ["/usr/bin/git", "-c", "protocol.file.allow=always"]
