# Copyright 2022-2026 The Ramble Authors
#
# Licensed under the Apache License, Version 2.0 <LICENSE-APACHE or
# https://www.apache.org/licenses/LICENSE-2.0> or the MIT license
# <LICENSE-MIT or https://opensource.org/licenses/MIT>, at your
# option. This file may not be copied, modified, or distributed
# except according to those terms.

import argparse
import importlib.util
import os
import shutil
import stat
import subprocess
import sys

import pytest

import ramble.config
import ramble.util.stager as stager
from ramble.workspace import workspace


def _restore_perms(path):
    if os.path.isdir(path) and not os.path.islink(path):
        os.chmod(path, stat.S_IRWXU)
        for root, dirs, files in os.walk(path, topdown=True, followlinks=False):
            for name in dirs:
                entry = os.path.join(root, name)
                if not os.path.islink(entry):
                    os.chmod(entry, stat.S_IRWXU)
            for name in files:
                entry = os.path.join(root, name)
                if not os.path.islink(entry):
                    os.chmod(entry, stat.S_IRUSR | stat.S_IWUSR)
    elif os.path.exists(path) and not os.path.islink(path):
        os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)


def _load_stager_module():
    spec = importlib.util.spec_from_file_location(
        "_ramble_stager_test", stager.get_stager_source_path()
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def stage(tmpdir):
    script = tmpdir.join("_ramble_stager.py")
    script.write(stager.get_stager_script())

    def _run(method, srcs, dst, run_dir=None):
        src_list = [str(s) for s in srcs] if isinstance(srcs, (list, tuple)) else [str(srcs)]
        cmd = [sys.executable, str(script), "--method", method, "--dst", str(dst)]
        if run_dir is not None:
            cmd += ["--run-dir", str(run_dir)]
        return subprocess.run(
            cmd + ["--"] + src_list,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            universal_newlines=True,
            check=False,
        )

    return _run


def test_stager_getters_and_write_utilities(tmpdir, mutable_config):
    assert "Ramble File Stager" in stager.get_stager_script()
    assert stager.get_stager_exec_path() == "{workspace_shared}/utilities/_ramble_stager.py"

    ws_root = str(tmpdir.mkdir("ws"))
    with ramble.config.override("config:generate_file_editing_scripts", False):
        workspace.Workspace(ws_root, True).write_utilities()

    util_dir = os.path.join(ws_root, "shared", "utilities")
    assert os.path.exists(os.path.join(util_dir, "_ramble_stager.py"))
    assert not os.path.exists(os.path.join(util_dir, "_ramble_file_editor.py"))


def test_cp_explicit_dir_overlay_readonly_and_symlinks(tmp_path, stage):
    src = tmp_path / "0.orig"
    (src / "ro_sub").mkdir(parents=True)
    ro_file = src / "ro_sub" / "ro.txt"
    ro_file.write_text("v1", encoding="utf-8")
    (src / ".hidden").write_text("h", encoding="utf-8")
    src_link = tmp_path / "src_link"
    os.symlink(str(src), str(src_link))

    real_ws = tmp_path / "real_ws"
    (real_ws / "exp").mkdir(parents=True)
    ws_link = tmp_path / "ws_link"
    os.symlink(str(real_ws), str(ws_link))
    run_dir = ws_link / "exp"
    dst = run_dir / "0"

    upstream = tmp_path / "upstream.txt"
    upstream.write_text("orig", encoding="utf-8")

    try:
        os.chmod(ro_file, 0o444)
        os.chmod(src / "ro_sub", 0o555)
        assert stage("cp", src, dst, run_dir).returncode == 0
        assert sorted(os.listdir(dst)) == [".hidden", "ro_sub"]

        (dst / "extra.txt").write_text("keep", encoding="utf-8")
        os.unlink(dst / ".hidden")
        os.symlink(str(upstream), str(dst / ".hidden"))
        os.chmod(dst, 0o555)

        os.chmod(src / "ro_sub", 0o755)
        os.chmod(ro_file, 0o644)
        ro_file.write_text("v2", encoding="utf-8")
        os.chmod(ro_file, 0o444)
        os.chmod(src / "ro_sub", 0o555)

        res = stage("cp", src_link, dst, run_dir)
        assert res.returncode == 0, res.stderr
        assert sorted(os.listdir(dst)) == [".hidden", "extra.txt", "ro_sub"]
        assert not (dst / "0.orig").exists() and not (dst / "src_link").exists()
        assert (dst / "ro_sub" / "ro.txt").read_text(encoding="utf-8") == "v2"
        assert not (dst / ".hidden").is_symlink()
        assert upstream.read_text(encoding="utf-8") == "orig"
    finally:
        _restore_perms(str(src))
        _restore_perms(str(dst))


def test_cp_files_symlinks_and_into_dir_merge(tmp_path, stage):
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    (run_dir / "execute_experiment").write_text("keep", encoding="utf-8")

    # Read-only single file overwrite (and parent auto-creation)
    src_file = tmp_path / "in.txt"
    src_file.write_text("v1", encoding="utf-8")
    os.chmod(src_file, 0o444)
    dst_file = run_dir / "sub" / "out.txt"
    try:
        assert stage("cp", src_file, dst_file, run_dir).returncode == 0
        os.chmod(src_file, 0o644)
        src_file.write_text("v2", encoding="utf-8")
        os.chmod(src_file, 0o444)
        assert stage("cp", src_file, dst_file, run_dir).returncode == 0
        assert dst_file.read_text(encoding="utf-8") == "v2"
    finally:
        _restore_perms(str(src_file))
        _restore_perms(str(dst_file))

    # Dir replaces file or broken symlink, and unlinks dir symlink without touching upstream
    src_dir = tmp_path / "src_dir"
    src_dir.mkdir()
    (src_dir / "a.txt").write_text("a", encoding="utf-8")
    upstream = tmp_path / "upstream"
    upstream.mkdir()
    (upstream / "keep.txt").write_text("k", encoding="utf-8")

    as_file = run_dir / "as_file"
    as_file.write_text("old", encoding="utf-8")
    broken = run_dir / "broken"
    os.symlink(str(tmp_path / "missing"), str(broken))
    sym_dir = run_dir / "sym_dir"
    os.symlink(str(upstream), str(sym_dir))
    for target in (as_file, broken, sym_dir):
        assert stage("cp", src_dir, target, run_dir).returncode == 0
        assert target.is_dir() and not target.is_symlink() and (target / "a.txt").exists()
    assert os.listdir(upstream) == ["keep.txt"]

    # Into-dir merges, unlinks conflicting file symlink (e.g. wrf), and handles 0555 subdir
    sym_file = run_dir / "in.txt"
    os.symlink(str(src_file), str(sym_file))
    assert stage("cp", src_file, f"{run_dir}/.", run_dir).returncode == 0
    assert not sym_file.is_symlink()

    src1 = tmp_path / "s1" / "RESTART"
    src1.mkdir(parents=True)
    (src1 / "a.nc").write_text("a", encoding="utf-8")
    src2 = tmp_path / "s2" / "RESTART"
    src2.mkdir(parents=True)
    (src2 / "b.nc").write_text("b", encoding="utf-8")
    try:
        os.chmod(src1, 0o555)
        assert stage("cp", src1, run_dir, run_dir).returncode == 0
        assert stage("cp", src2, f"{run_dir}/", run_dir).returncode == 0
        assert (run_dir / "execute_experiment").exists()
        assert sorted(os.listdir(run_dir / "RESTART")) == ["a.nc", "b.nc"]
    finally:
        _restore_perms(str(src1))
        _restore_perms(str(run_dir))


def test_cp_external_and_safety_guards(tmp_path, stage):
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    src = tmp_path / "src_dir"
    src.mkdir()
    (src / "staged.txt").write_text("hi", encoding="utf-8")

    fake_tmp = tmp_path / "fake_tmp"
    unrelated_ro = fake_tmp / "unrelated_ro"
    unrelated_ro.mkdir(parents=True)
    os.chmod(unrelated_ro, 0o555)
    escape = run_dir / "escape"
    os.symlink(str(fake_tmp), str(escape))
    ext_link = tmp_path / "ext_link"
    os.symlink(str(fake_tmp), str(ext_link))
    keep = run_dir / "keep"
    keep.mkdir()
    (keep / "ok.txt").write_text("ok", encoding="utf-8")

    try:
        # Empty dst, same dir, missing src, external dir, escaped parent, and external dir symlink
        assert stage("cp", src, "", run_dir).returncode != 0
        assert stage("cp", src, src, run_dir).returncode != 0
        assert stage("cp", tmp_path / "nope", keep, run_dir).returncode != 0
        assert stage("cp", src, fake_tmp, run_dir).returncode != 0
        assert stage("cp", src, escape / "unrelated_ro", run_dir).returncode != 0
        assert stage("cp", src, ext_link, run_dir).returncode != 0
        assert (keep / "ok.txt").exists() and ext_link.is_symlink()
        assert not (fake_tmp / "staged.txt").exists()
        assert stat.S_IMODE(os.lstat(unrelated_ro).st_mode) == 0o555

        # Trailing '/.' stages safely into external dir without touching unrelated_ro
        assert stage("cp", src, f"{fake_tmp}/.", run_dir).returncode == 0
        assert (fake_tmp / "src_dir" / "staged.txt").exists()
        assert stat.S_IMODE(os.lstat(unrelated_ro).st_mode) == 0o555
    finally:
        _restore_perms(str(fake_tmp))


def test_symbolic_link_hard_link_and_install(tmp_path, stage):
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    upstream = tmp_path / "upstream"
    upstream.mkdir()
    (upstream / "d.txt").write_text("d", encoding="utf-8")

    for target, link_path in (
        (run_dir / "link", run_dir / "link"),
        (f"{run_dir}/", run_dir / "upstream"),
    ):
        for _ in range(2):
            assert stage("symbolic_link", upstream, target, run_dir).returncode == 0
            assert link_path.is_symlink() and os.listdir(upstream) == ["d.txt"]

    tool = tmp_path / "tool.sh"
    tool.write_text("#!/bin/sh\necho ok\n", encoding="utf-8")
    hl, inst = run_dir / "hl" / "tool.sh", run_dir / "bin" / "tool.sh"
    for _ in range(2):
        assert stage("hard_link", tool, hl, run_dir).returncode == 0
        assert stage("install", tool, inst, run_dir).returncode == 0
    assert os.path.samefile(tool, hl) and inst.is_file()


def test_rsync_commands_and_guards(tmp_path, monkeypatch):
    module = _load_stager_module()
    recorded = []
    monkeypatch.setattr(
        module.subprocess,
        "run",
        lambda cmd, check=False: (recorded.append(cmd), subprocess.CompletedProcess(cmd, 0))[1],
    )

    upstream = tmp_path / "upstream"
    upstream.mkdir()
    (upstream / "keep.txt").write_text("k", encoding="utf-8")
    src = tmp_path / "0.orig"
    (src / "ro_sub").mkdir(parents=True)
    src_link = tmp_path / "src_link"
    os.symlink(str(src), str(src_link))
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    dst = run_dir / "0"

    def call(src_path, target):
        return module.perform_stage(
            argparse.Namespace(
                method="rsync", dst=str(target), run_dir=str(run_dir), srcs=[str(src_path)]
            )
        )

    assert call(src, dst) == 0 and call(src_link, dst) == 0
    assert recorded == [
        ["rsync", "-Lr", "--", f"{src}/", str(dst)],
        ["rsync", "-Lr", "--", f"{src_link}/", str(dst)],
    ]

    os.symlink(str(upstream), str(dst))
    assert call(src, dst) == 0 and not dst.is_symlink() and os.listdir(upstream) == ["keep.txt"]

    (dst / "ro_sub").mkdir(parents=True)
    os.chmod(dst / "ro_sub", 0o555)
    try:
        assert call(src, dst) == 0
        assert (os.lstat(dst / "ro_sub").st_mode & stat.S_IRWXU) == stat.S_IRWXU
    finally:
        _restore_perms(str(dst))

    entry_link = run_dir / "0.orig"
    os.symlink(str(upstream), str(entry_link))
    assert call(src, f"{run_dir}/") == 0 and not entry_link.is_symlink()
    assert recorded[-1] == ["rsync", "-Lr", "--", str(src), f"{run_dir}/"]

    external = tmp_path / "external"
    external.mkdir()
    before = len(recorded)
    assert call(src, external) != 0 and len(recorded) == before


@pytest.mark.skipif(shutil.which("rsync") is None, reason="rsync is not installed")
def test_rsync_real_smoke(tmp_path, stage):
    src, run_dir = tmp_path / "0.orig", tmp_path / "run"
    src.mkdir()
    run_dir.mkdir()
    (src / "U").write_text("v1", encoding="utf-8")
    dst = run_dir / "0"
    assert stage("rsync", src, dst, run_dir).returncode == 0
    assert os.listdir(dst) == ["U"]
    (src / "U").write_text("v2_updated", encoding="utf-8")
    assert stage("rsync", src, dst, run_dir).returncode == 0
    assert (dst / "U").read_text(encoding="utf-8") == "v2_updated"
