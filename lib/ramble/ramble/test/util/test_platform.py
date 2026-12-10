# Copyright 2022-2026 The Ramble Authors
#
# Licensed under the Apache License, Version 2.0 <LICENSE-APACHE or
# https://www.apache.org/licenses/LICENSE-2.0> or the MIT license
# <LICENSE-MIT or https://opensource.org/licenses/MIT>, at your
# option. This file may not be copied, modified, or distributed
# except according to those terms.

import builtins
import platform
import sys
import types

import pytest

import ramble.util.platform as r_platform


@pytest.mark.parametrize(
    "system_name,expected",
    [
        ("Linux", "linux"),
        ("Darwin", "darwin"),
        ("Windows", "windows"),
    ],
)
def test_host_platform(monkeypatch, system_name, expected):
    monkeypatch.setattr(platform, "system", lambda: system_name)
    assert r_platform.host_platform() == expected


@pytest.mark.parametrize(
    "dist_id,dist_version,expected",
    [
        ("ubuntu", "22.04", "ubuntu22.04"),
        ("ubuntu", "22.04.3", "ubuntu22.04"),
        ("rhel", "8.9", "rhel8"),
        ("centos", "7", "centos7"),
        ("debian", "wheezy/sid", "debianwheezy"),
        ("pop-os", "22.04", "pop_os22"),
        ("arch", "", "arch"),
        ("", "", "unknown"),
    ],
)
def test_host_os_linux(monkeypatch, dist_id, dist_version, expected):
    monkeypatch.setattr(platform, "system", lambda: "Linux")

    fake_distro = types.SimpleNamespace(
        id=lambda: dist_id,
        version=lambda: dist_version,
    )
    monkeypatch.setitem(sys.modules, "distro", fake_distro)
    assert r_platform.host_os() == expected


def test_host_os_linux_missing_distro(monkeypatch):
    monkeypatch.setattr(platform, "system", lambda: "Linux")

    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "distro":
            raise ImportError("No module named 'distro'")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    assert r_platform.host_os() == "unknown"


@pytest.mark.parametrize(
    "mac_ver,release,expected",
    [
        (("14.5", ("", "", ""), "arm64"), "23.5.0", "macos14.5"),
        (("", ("", "", ""), ""), "23.5.0", "darwin23.5.0"),
        (("", ("", "", ""), ""), "", "macos"),
    ],
)
def test_host_os_darwin(monkeypatch, mac_ver, release, expected):
    monkeypatch.setattr(platform, "system", lambda: "Darwin")
    monkeypatch.setattr(platform, "mac_ver", lambda: mac_ver)
    monkeypatch.setattr(platform, "release", lambda: release)
    assert r_platform.host_os() == expected


@pytest.mark.parametrize(
    "system_name,release,expected",
    [
        ("Windows", "10", "windows10"),
        ("Windows", "", "windows"),
        ("FreeBSD", "14.0-RELEASE", "freebsd14.0_RELEASE"),
        ("", "", "unknown"),
    ],
)
def test_host_os_windows_and_other(monkeypatch, system_name, release, expected):
    monkeypatch.setattr(platform, "system", lambda: system_name)
    monkeypatch.setattr(platform, "release", lambda: release)
    assert r_platform.host_os() == expected


def test_host_target_archspec(monkeypatch):
    fake_cpu = types.SimpleNamespace(host=lambda: types.SimpleNamespace(name="zen3"))
    fake_archspec = types.SimpleNamespace(cpu=fake_cpu)
    monkeypatch.setitem(sys.modules, "archspec", fake_archspec)
    monkeypatch.setitem(sys.modules, "archspec.cpu", fake_cpu)

    assert r_platform.host_target() == "zen3"


def test_host_target_fallback_on_error(monkeypatch):
    def raise_error():
        raise RuntimeError("cannot detect cpu")

    fake_cpu = types.SimpleNamespace(host=raise_error)
    fake_archspec = types.SimpleNamespace(cpu=fake_cpu)
    monkeypatch.setitem(sys.modules, "archspec", fake_archspec)
    monkeypatch.setitem(sys.modules, "archspec.cpu", fake_cpu)
    monkeypatch.setattr(platform, "machine", lambda: "x86_64")

    assert r_platform.host_target() == "x86_64"


def test_host_target_fallback_on_import_error(monkeypatch):
    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "archspec" or name.startswith("archspec."):
            raise ImportError("No module named 'archspec'")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    monkeypatch.setattr(platform, "machine", lambda: "aarch64")

    assert r_platform.host_target() == "aarch64"


def test_host_target_unknown_fallback(monkeypatch):
    def raise_error():
        raise RuntimeError("cannot detect cpu")

    fake_cpu = types.SimpleNamespace(host=raise_error)
    fake_archspec = types.SimpleNamespace(cpu=fake_cpu)
    monkeypatch.setitem(sys.modules, "archspec", fake_archspec)
    monkeypatch.setitem(sys.modules, "archspec.cpu", fake_cpu)
    monkeypatch.setattr(platform, "machine", lambda: "")

    assert r_platform.host_target() == "unknown"


def test_host_architecture(monkeypatch):
    monkeypatch.setattr(r_platform, "host_platform", lambda: "linux")
    monkeypatch.setattr(r_platform, "host_os", lambda: "ubuntu22.04")
    monkeypatch.setattr(r_platform, "host_target", lambda: "zen3")

    assert r_platform.host_architecture() == "linux-ubuntu22.04-zen3"


def test_host_architecture_live():
    arch = r_platform.host_architecture()
    parts = arch.split("-")
    assert len(parts) == 3
    assert all(parts)
