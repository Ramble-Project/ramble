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
    git_util.git.cache_clear()
    yield
    git_util.git.cache_clear()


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

    # Repeated call uses memoized cache
    git_exe_again = git_util.git()
    assert git_exe_again is git_exe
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


def test_git_required_forwarded(monkeypatch):
    calls = []

    def fake_which(name, required=False):
        calls.append((name, required))
        return exe.PrefixedExecutable("/usr/bin/git")

    monkeypatch.setattr(exe, "which", fake_which)

    git_exe = git_util.git(required=True)
    assert git_exe is not None
    assert calls == [("git", True)]
