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


def _restore_tree_perms(path):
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


def test_stager_script_getters():
    content = stager.get_stager_script()
    assert "Ramble File Stager" in content
    assert stager.get_stager_exec_path() == "{workspace_shared}/utilities/_ramble_stager.py"


def test_write_utilities_always_writes_stager(tmpdir, mutable_config):
    ws_root = str(tmpdir.mkdir("ws"))
    with ramble.config.override("config:generate_file_editing_scripts", False):
        ws = workspace.Workspace(ws_root, True)
        ws.write_utilities()

    util_dir = os.path.join(ws_root, "shared", "utilities")
    assert os.path.exists(os.path.join(util_dir, "_ramble_stager.py"))
    assert not os.path.exists(os.path.join(util_dir, "_ramble_file_editor.py"))


@pytest.fixture
def run_stager(tmpdir):
    script_path = tmpdir.join("_ramble_stager.py")
    script_path.write(stager.get_stager_script())

    def _run(*args, cwd=None):
        return subprocess.run(
            [sys.executable, str(script_path)] + list(args),
            cwd=cwd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            universal_newlines=True,
            check=False,
        )

    return _run


def test_cp_explicit_dir_default_overlays_without_nesting(tmp_path, run_stager):
    src = tmp_path / "0.orig"
    src.mkdir()
    (src / "U").write_text("v1", encoding="utf-8")
    (src / ".hidden").write_text("h", encoding="utf-8")
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    dst = run_dir / "0"

    r1 = run_stager("--method", "cp", "--dst", str(dst), "--run-dir", str(run_dir), "--", str(src))
    assert r1.returncode == 0, r1.stderr
    assert sorted(os.listdir(dst)) == [".hidden", "U"]

    (dst / "extra.txt").write_text("keep", encoding="utf-8")
    (src / "U").write_text("v2", encoding="utf-8")

    r2 = run_stager("--method", "cp", "--dst", str(dst), "--run-dir", str(run_dir), "--", str(src))
    assert r2.returncode == 0, r2.stderr
    assert sorted(os.listdir(dst)) == [".hidden", "U", "extra.txt"]
    assert not (dst / "0.orig").exists()
    assert (dst / "U").read_text(encoding="utf-8") == "v2"
    assert (dst / "extra.txt").read_text(encoding="utf-8") == "keep"


def test_cp_explicit_dir_replace_clears_stale_without_nesting(tmp_path, run_stager):
    src = tmp_path / "0.orig"
    src.mkdir()
    (src / "U").write_text("v1", encoding="utf-8")
    (src / ".hidden").write_text("h", encoding="utf-8")
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    dst = run_dir / "0"

    r1 = run_stager(
        "--method",
        "cp",
        "--dst",
        str(dst),
        "--run-dir",
        str(run_dir),
        "--replace",
        "--",
        str(src),
    )
    assert r1.returncode == 0, r1.stderr

    (dst / "stale.txt").write_text("old", encoding="utf-8")
    (src / "U").write_text("v2", encoding="utf-8")

    r2 = run_stager(
        "--method",
        "cp",
        "--dst",
        str(dst),
        "--run-dir",
        str(run_dir),
        "--replace",
        "--",
        str(src),
    )
    assert r2.returncode == 0, r2.stderr
    assert sorted(os.listdir(dst)) == [".hidden", "U"]
    assert not (dst / "0.orig").exists()
    assert not (dst / "stale.txt").exists()
    assert (dst / "U").read_text(encoding="utf-8") == "v2"


@pytest.mark.parametrize("extra_args", [[], ["--replace"]])
def test_cp_readonly_files_and_nested_dirs(tmp_path, run_stager, extra_args):
    src = tmp_path / "src_dir"
    nested = src / "ro_sub"
    nested.mkdir(parents=True)
    ro_file = nested / "ro.txt"
    ro_file.write_text("v1", encoding="utf-8")
    os.chmod(ro_file, 0o444)
    os.chmod(nested, 0o555)
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    dst = run_dir / "dst_dir"

    try:
        r1 = run_stager(
            "--method",
            "cp",
            "--dst",
            str(dst),
            "--run-dir",
            str(run_dir),
            *extra_args,
            "--",
            str(src),
        )
        assert r1.returncode == 0, r1.stderr

        os.chmod(nested, 0o755)
        os.chmod(ro_file, 0o644)
        ro_file.write_text("v2", encoding="utf-8")
        os.chmod(ro_file, 0o444)
        os.chmod(nested, 0o555)
        os.chmod(dst, 0o555)

        r2 = run_stager(
            "--method",
            "cp",
            "--dst",
            str(dst),
            "--run-dir",
            str(run_dir),
            *extra_args,
            "--",
            str(src),
        )
        assert r2.returncode == 0, r2.stderr
        assert (dst / "ro_sub" / "ro.txt").read_text(encoding="utf-8") == "v2"
        assert not (dst / "src_dir").exists()
    finally:
        _restore_tree_perms(str(src))
        _restore_tree_perms(str(dst))


def test_cp_overlay_with_symlink_src_and_matching_dst_symlink(tmp_path, run_stager):
    real_src = tmp_path / "real_src"
    real_src.mkdir()
    (real_src / "f.txt").write_text("new", encoding="utf-8")
    src_link = tmp_path / "src_link"
    os.symlink(str(real_src), str(src_link))

    upstream = tmp_path / "upstream.txt"
    upstream.write_text("untouched", encoding="utf-8")

    dst = tmp_path / "dst"
    dst.mkdir()
    os.symlink(str(upstream), str(dst / "f.txt"))

    r = run_stager("--method", "cp", "--dst", str(dst), "--", str(src_link))
    assert r.returncode == 0, r.stderr
    assert not (dst / "f.txt").is_symlink()
    assert (dst / "f.txt").read_text(encoding="utf-8") == "new"
    assert upstream.read_text(encoding="utf-8") == "untouched"


def test_cp_readonly_single_file(tmp_path, run_stager):
    src = tmp_path / "in.txt"
    src.write_text("v1", encoding="utf-8")
    os.chmod(src, 0o444)
    dst = tmp_path / "sub" / "out.txt"

    try:
        assert run_stager("--method", "cp", "--dst", str(dst), "--", str(src)).returncode == 0
        os.chmod(src, 0o644)
        src.write_text("v2", encoding="utf-8")
        os.chmod(src, 0o444)

        r2 = run_stager("--method", "cp", "--dst", str(dst), "--", str(src))
        assert r2.returncode == 0, r2.stderr
        assert dst.read_text(encoding="utf-8") == "v2"
    finally:
        _restore_tree_perms(str(src))
        _restore_tree_perms(str(dst))


def test_cp_breaks_existing_symlinks_without_mutating_upstream(tmp_path, run_stager):
    upstream_dir = tmp_path / "upstream_dir"
    upstream_dir.mkdir()
    (upstream_dir / "keep.txt").write_text("orig", encoding="utf-8")

    new_src = tmp_path / "new_src"
    new_src.mkdir()
    (new_src / "fresh.txt").write_text("new", encoding="utf-8")

    dst_dir = tmp_path / "staged"
    os.symlink(str(upstream_dir), str(dst_dir))

    r1 = run_stager("--method", "cp", "--dst", str(dst_dir), "--", str(new_src))
    assert r1.returncode == 0, r1.stderr
    assert not dst_dir.is_symlink()
    assert os.listdir(dst_dir) == ["fresh.txt"]
    assert os.listdir(upstream_dir) == ["keep.txt"]

    upstream_file = tmp_path / "upstream.txt"
    upstream_file.write_text("upstream", encoding="utf-8")
    dst_file = tmp_path / "run" / "upstream.txt"
    dst_file.parent.mkdir()
    os.symlink(str(upstream_file), str(dst_file))

    r2 = run_stager(
        "--method",
        "cp",
        "--dst",
        str(dst_file.parent),
        "--into-dir",
        "--",
        str(upstream_file),
    )
    assert r2.returncode == 0, r2.stderr
    assert not dst_file.is_symlink()
    assert dst_file.read_text(encoding="utf-8") == "upstream"


def test_cp_replaces_file_or_broken_symlink_with_dir(tmp_path, run_stager):
    src = tmp_path / "src_dir"
    src.mkdir()
    (src / "a.txt").write_text("a", encoding="utf-8")

    dst_file = tmp_path / "as_file"
    dst_file.write_text("old", encoding="utf-8")
    assert run_stager("--method", "cp", "--dst", str(dst_file), "--", str(src)).returncode == 0
    assert dst_file.is_dir() and (dst_file / "a.txt").exists()

    dst_broken = tmp_path / "broken"
    os.symlink(str(tmp_path / "nonexistent"), str(dst_broken))
    assert run_stager("--method", "cp", "--dst", str(dst_broken), "--", str(src)).returncode == 0
    assert dst_broken.is_dir() and (dst_broken / "a.txt").exists()


def test_cp_safety_guards(tmp_path, run_stager):
    run_dir = tmp_path / "run"
    parent = run_dir / "parent"
    child = parent / "child"
    child.mkdir(parents=True)
    (child / "data.txt").write_text("precious", encoding="utf-8")

    # --replace when dst is ancestor of src (even inside run_dir)
    r_ancestor = run_stager(
        "--method",
        "cp",
        "--dst",
        str(parent),
        "--run-dir",
        str(run_dir),
        "--replace",
        "--",
        str(child),
    )
    assert r_ancestor.returncode != 0
    assert (child / "data.txt").exists()

    # --replace without --run-dir or with nonexistent --run-dir
    assert (
        run_stager("--method", "cp", "--dst", str(child), "--replace", "--", str(child)).returncode
        != 0
    )
    assert (
        run_stager(
            "--method",
            "cp",
            "--dst",
            str(child),
            "--run-dir",
            str(tmp_path / "missing_run"),
            "--replace",
            "--",
            str(child),
        ).returncode
        != 0
    )

    # dst == src (both with and without --replace)
    assert (
        run_stager(
            "--method", "cp", "--dst", str(child), "--run-dir", str(run_dir), "--", str(child)
        ).returncode
        != 0
    )
    assert (
        run_stager(
            "--method",
            "cp",
            "--dst",
            str(child),
            "--run-dir",
            str(run_dir),
            "--replace",
            "--",
            str(child),
        ).returncode
        != 0
    )
    assert (child / "data.txt").exists()

    # --into-dir and --no-into-dir together
    assert (
        run_stager(
            "--method",
            "cp",
            "--dst",
            str(parent),
            "--into-dir",
            "--no-into-dir",
            "--",
            str(child),
        ).returncode
        != 0
    )

    # --replace with --into-dir, trailing slash, or multiple sources
    assert (
        run_stager(
            "--method",
            "cp",
            "--dst",
            str(parent),
            "--run-dir",
            str(run_dir),
            "--into-dir",
            "--replace",
            "--",
            str(child),
        ).returncode
        != 0
    )
    assert (
        run_stager(
            "--method",
            "cp",
            "--dst",
            f"{parent}{os.sep}",
            "--run-dir",
            str(run_dir),
            "--replace",
            "--",
            str(child),
        ).returncode
        != 0
    )
    other = tmp_path / "other"
    other.mkdir()
    assert (
        run_stager(
            "--method",
            "cp",
            "--dst",
            str(parent),
            "--run-dir",
            str(run_dir),
            "--replace",
            "--",
            str(child),
            str(other),
        ).returncode
        != 0
    )

    # dst == run_dir: refused with --replace, falls back to into-dir without --replace
    marker = run_dir / "execute_experiment"
    marker.write_text("#!/bin/bash\n", encoding="utf-8")
    r_run_rep = run_stager(
        "--method",
        "cp",
        "--dst",
        str(run_dir),
        "--run-dir",
        str(run_dir),
        "--replace",
        "--",
        str(child),
    )
    assert r_run_rep.returncode != 0
    assert marker.exists()

    r_run = run_stager(
        "--method", "cp", "--dst", str(run_dir), "--run-dir", str(run_dir), "--", str(child)
    )
    assert r_run.returncode == 0, r_run.stderr
    assert marker.exists()
    assert (run_dir / "child" / "data.txt").exists()

    # missing src must not remove existing dst even with --replace
    keep = run_dir / "keep"
    keep.mkdir()
    (keep / "ok.txt").write_text("ok", encoding="utf-8")
    r_missing = run_stager(
        "--method",
        "cp",
        "--dst",
        str(keep),
        "--run-dir",
        str(run_dir),
        "--replace",
        "--",
        str(tmp_path / "does_not_exist"),
    )
    assert r_missing.returncode != 0
    assert (keep / "ok.txt").exists()


def test_cp_external_dir_guards_and_symlinked_run_dir(tmp_path, run_stager):
    real_ws = tmp_path / "real_ws"
    run_dir = real_ws / "exp"
    run_dir.mkdir(parents=True)

    src = tmp_path / "src_dir"
    src.mkdir()
    (src / "staged.txt").write_text("hello", encoding="utf-8")

    # Simulate an existing external directory like /tmp with an unrelated 0555 subdir
    fake_tmp = tmp_path / "fake_tmp"
    unrelated_ro = fake_tmp / "unrelated_ro"
    unrelated_ro.mkdir(parents=True)
    (fake_tmp / "existing.txt").write_text("keep", encoding="utf-8")
    os.chmod(unrelated_ro, 0o555)

    # Also test a symlinked parent inside run_dir escaping into fake_tmp
    escape_link = run_dir / "escape"
    os.symlink(str(fake_tmp), str(escape_link))
    escaped_sub = fake_tmp / "sub"
    escaped_sub.mkdir()
    (escaped_sub / "precious.txt").write_text("keep", encoding="utf-8")

    try:
        # --replace on external dir is refused
        r_ext_rep = run_stager(
            "--method",
            "cp",
            "--dst",
            str(fake_tmp),
            "--run-dir",
            str(run_dir),
            "--replace",
            "--",
            str(src),
        )
        assert r_ext_rep.returncode != 0
        assert (fake_tmp / "existing.txt").exists()
        assert stat.S_IMODE(os.lstat(unrelated_ro).st_mode) == 0o555

        # --replace through a symlinked parent inside run_dir is refused
        r_esc_rep = run_stager(
            "--method",
            "cp",
            "--dst",
            str(escape_link / "sub"),
            "--run-dir",
            str(run_dir),
            "--replace",
            "--",
            str(src),
        )
        assert r_esc_rep.returncode != 0
        assert (escaped_sub / "precious.txt").exists()

        # Implicit overlay (no --into-dir / --no-into-dir) onto existing external dir is refused
        r_ext_imp = run_stager(
            "--method",
            "cp",
            "--dst",
            str(fake_tmp),
            "--run-dir",
            str(run_dir),
            "--",
            str(src),
        )
        assert r_ext_imp.returncode != 0
        assert "outside experiment run directory" in r_ext_imp.stderr
        assert not (fake_tmp / "staged.txt").exists()
        assert stat.S_IMODE(os.lstat(unrelated_ro).st_mode) == 0o555

        # Explicit --into-dir stages into fake_tmp/src_dir without touching unrelated_ro
        r_ext_into = run_stager(
            "--method",
            "cp",
            "--dst",
            str(fake_tmp),
            "--run-dir",
            str(run_dir),
            "--into-dir",
            "--",
            str(src),
        )
        assert r_ext_into.returncode == 0, r_ext_into.stderr
        assert (fake_tmp / "src_dir" / "staged.txt").exists()
        assert stat.S_IMODE(os.lstat(unrelated_ro).st_mode) == 0o555

        # Explicit --no-into-dir overlays contents without chmod-walking unrelated_ro
        r_ext_ov = run_stager(
            "--method",
            "cp",
            "--dst",
            str(fake_tmp),
            "--run-dir",
            str(run_dir),
            "--no-into-dir",
            "--",
            str(src),
        )
        assert r_ext_ov.returncode == 0, r_ext_ov.stderr
        assert (fake_tmp / "staged.txt").exists()
        assert stat.S_IMODE(os.lstat(unrelated_ro).st_mode) == 0o555

        # Symlinked workspace/run_dir path outside RAMBLE_ROOT still allows --replace inside it
        ws_link = tmp_path / "ws_link"
        os.symlink(str(real_ws), str(ws_link))
        linked_dst = ws_link / "exp" / "0"
        linked_dst.mkdir()
        (linked_dst / "stale.txt").write_text("old", encoding="utf-8")
        r_sym_ws = run_stager(
            "--method",
            "cp",
            "--dst",
            str(linked_dst),
            "--run-dir",
            str(ws_link / "exp"),
            "--replace",
            "--",
            str(src),
        )
        assert r_sym_ws.returncode == 0, r_sym_ws.stderr
        assert not (linked_dst / "stale.txt").exists()
        assert (linked_dst / "staged.txt").exists()
    finally:
        _restore_tree_perms(str(fake_tmp))


def test_cp_into_dir_merges_and_handles_trailing_slash_and_readonly(tmp_path, run_stager):
    src1 = tmp_path / "src1"
    (src1 / "RESTART").mkdir(parents=True)
    (src1 / "RESTART" / "a.nc").write_text("a1", encoding="utf-8")
    os.chmod(src1 / "RESTART", 0o555)

    src2 = tmp_path / "src2"
    (src2 / "RESTART").mkdir(parents=True)
    (src2 / "RESTART" / "b.nc").write_text("b2", encoding="utf-8")

    run_dir = tmp_path / "run"
    run_dir.mkdir()
    (run_dir / "execute_experiment").write_text("keep", encoding="utf-8")

    try:
        r1 = run_stager(
            "--method",
            "cp",
            "--dst",
            str(run_dir),
            "--into-dir",
            "--",
            str(src1 / "RESTART"),
        )
        assert r1.returncode == 0, r1.stderr

        r2 = run_stager(
            "--method",
            "cp",
            "--dst",
            f"{run_dir}{os.sep}",
            "--",
            str(src2 / "RESTART"),
        )
        assert r2.returncode == 0, r2.stderr
        assert (run_dir / "execute_experiment").exists()
        assert sorted(os.listdir(run_dir / "RESTART")) == ["a.nc", "b.nc"]
    finally:
        _restore_tree_perms(str(src1))
        _restore_tree_perms(str(run_dir))


def test_cp_single_file_rename_and_single_dir_into_existing_scratch(tmp_path, run_stager):
    src_file = tmp_path / "decomposeParDict.128"
    src_file.write_text("v1", encoding="utf-8")
    dst_file = tmp_path / "system" / "decomposeParDict"

    assert (
        run_stager("--method", "cp", "--dst", str(dst_file), "--", str(src_file)).returncode == 0
    )
    assert dst_file.is_file()

    src_file.write_text("v2", encoding="utf-8")
    r2 = run_stager("--method", "cp", "--dst", str(dst_file), "--", str(src_file))
    assert r2.returncode == 0, r2.stderr
    assert dst_file.read_text(encoding="utf-8") == "v2"

    # Single dir into existing scratch dir (e.g. orca with into_dir=True)
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    (scratch / "existing.txt").write_text("keep", encoding="utf-8")
    only_dir = tmp_path / "only_dir"
    only_dir.mkdir()
    (only_dir / "x.txt").write_text("x", encoding="utf-8")

    r3 = run_stager("--method", "cp", "--dst", str(scratch), "--into-dir", "--", str(only_dir))
    assert r3.returncode == 0, r3.stderr
    assert (scratch / "existing.txt").exists()
    assert (scratch / "only_dir" / "x.txt").exists()


def test_symbolic_link_does_not_pollute_upstream_dir(tmp_path, run_stager):
    upstream = tmp_path / "upstream"
    upstream.mkdir()
    (upstream / "data.txt").write_text("d", encoding="utf-8")

    dst = tmp_path / "staged_link"
    for _ in range(2):
        r = run_stager("--method", "symbolic_link", "--dst", str(dst), "--", str(upstream))
        assert r.returncode == 0, r.stderr
        assert dst.is_symlink()
        assert os.readlink(dst) == str(upstream)
        assert os.listdir(upstream) == ["data.txt"]

    run_dir = tmp_path / "run"
    run_dir.mkdir()
    for _ in range(2):
        r = run_stager(
            "--method",
            "symbolic_link",
            "--dst",
            str(run_dir),
            "--into-dir",
            "--",
            str(upstream),
        )
        assert r.returncode == 0, r.stderr
        assert (run_dir / "upstream").is_symlink()
        assert os.listdir(upstream) == ["data.txt"]


def test_hard_link_and_install_methods(tmp_path, run_stager):
    src = tmp_path / "tool.sh"
    src.write_text("#!/bin/sh\necho ok\n", encoding="utf-8")

    hl = tmp_path / "hl" / "tool.sh"
    for _ in range(2):
        assert (
            run_stager("--method", "hard_link", "--dst", str(hl), "--", str(src)).returncode == 0
        )
    assert os.path.samefile(src, hl)

    inst = tmp_path / "bin" / "tool.sh"
    for _ in range(2):
        assert (
            run_stager("--method", "install", "--dst", str(inst), "--", str(src)).returncode == 0
        )
    assert inst.is_file()


def _load_stager_module():
    spec = importlib.util.spec_from_file_location(
        "_ramble_stager_test", stager.get_stager_source_path()
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_rsync_commands_and_guards(tmp_path, monkeypatch):
    """Verify rsync argv, symlink cleanup, 0555 chmod, and guards without needing rsync."""
    module = _load_stager_module()
    recorded = []

    def fake_run(cmd, check=False):
        recorded.append(cmd)
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(module.subprocess, "run", fake_run)

    upstream = tmp_path / "upstream"
    upstream.mkdir()
    (upstream / "keep.txt").write_text("orig", encoding="utf-8")

    src = tmp_path / "0.orig"
    (src / "ro_sub").mkdir(parents=True)
    (src / "U").write_text("v1", encoding="utf-8")
    src_link = tmp_path / "src_link"
    os.symlink(str(src), str(src_link))

    run_dir = tmp_path / "run"
    run_dir.mkdir()
    dst = run_dir / "0"

    def call(src_paths, target, into_dir=False, replace=False):
        return module.perform_stage(
            argparse.Namespace(
                method="rsync",
                dst=str(target),
                run_dir=str(run_dir),
                into_dir=into_dir,
                no_into_dir=False,
                replace=replace,
                srcs=[str(p) for p in src_paths],
            )
        )

    # Run 1 (dst missing) and symlinked src both pass trailing '/' so rsync copies contents
    assert call([src], dst) == 0
    assert call([src_link], dst) == 0
    assert recorded[-2:] == [
        ["rsync", "-Lr", "--", f"{src}{os.sep}", str(dst)],
        ["rsync", "-Lr", "--", f"{src_link}{os.sep}", str(dst)],
    ]

    # Existing directory symlink at dst is unlinked before rsync runs (upstream untouched)
    os.symlink(str(upstream), str(dst))
    assert call([src], dst) == 0
    assert not dst.is_symlink()
    assert os.listdir(upstream) == ["keep.txt"]
    assert recorded[-1] == ["rsync", "-Lr", "--", f"{src}{os.sep}", str(dst)]

    # Overlay makes pre-existing 0555 matching subdir writable without removing dst
    (dst / "ro_sub").mkdir(parents=True)
    (dst / "extra.txt").write_text("keep", encoding="utf-8")
    os.chmod(dst / "ro_sub", 0o555)
    try:
        assert call([src], dst) == 0
        assert (os.lstat(dst / "ro_sub").st_mode & stat.S_IRWXU) == stat.S_IRWXU
        assert (dst / "extra.txt").exists()
        assert recorded[-1] == ["rsync", "-Lr", "--", f"{src}{os.sep}", str(dst)]

        # --replace removes dst and still passes trailing '/'
        assert call([src], dst, replace=True) == 0
        assert not dst.exists()
        assert recorded[-1] == ["rsync", "-Lr", "--", f"{src}{os.sep}", str(dst)]
    finally:
        _restore_tree_perms(str(dst))

    # --replace outside run_dir is refused without invoking rsync
    external = tmp_path / "external"
    external.mkdir()
    count_before = len(recorded)
    assert call([src], external, replace=True) != 0
    assert external.exists()
    assert len(recorded) == count_before

    # --into-dir unlinks conflicting symlink and does NOT add trailing '/'
    entry_link = run_dir / "0.orig"
    os.symlink(str(upstream), str(entry_link))
    assert call([src], run_dir, into_dir=True) == 0
    assert not entry_link.is_symlink()
    assert os.listdir(upstream) == ["keep.txt"]
    assert recorded[-1] == ["rsync", "-Lr", "--", str(src), str(run_dir)]


@pytest.mark.skipif(shutil.which("rsync") is None, reason="rsync is not installed")
def test_rsync_real_smoke(tmp_path, run_stager):
    src = tmp_path / "0.orig"
    src.mkdir()
    (src / "U").write_text("v1", encoding="utf-8")
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    dst = run_dir / "0"

    assert (
        run_stager(
            "--method", "rsync", "--dst", str(dst), "--run-dir", str(run_dir), "--", str(src)
        ).returncode
        == 0
    )
    assert os.listdir(dst) == ["U"]

    (dst / "extra.txt").write_text("keep", encoding="utf-8")
    (src / "U").write_text("v2_updated", encoding="utf-8")
    assert (
        run_stager(
            "--method", "rsync", "--dst", str(dst), "--run-dir", str(run_dir), "--", str(src)
        ).returncode
        == 0
    )
    assert sorted(os.listdir(dst)) == ["U", "extra.txt"]
    assert (dst / "U").read_text(encoding="utf-8") == "v2_updated"

    assert (
        run_stager(
            "--method",
            "rsync",
            "--dst",
            str(dst),
            "--run-dir",
            str(run_dir),
            "--replace",
            "--",
            str(src),
        ).returncode
        == 0
    )
    assert os.listdir(dst) == ["U"]
