# Copyright 2022-2026 The Ramble Authors
#
# Licensed under the Apache License, Version 2.0 <LICENSE-APACHE or
# https://www.apache.org/licenses/LICENSE-2.0> or the MIT license
# <LICENSE-MIT or https://opensource.org/licenses/MIT>, at your
# option. This file may not be copied, modified, or distributed
# except according to those terms.

import os
import stat

import pytest

import ramble.main
import ramble.workspace

pytestmark = pytest.mark.usefixtures("mutable_config", "mutable_mock_workspace_path")

workspace = ramble.main.RambleCommand("workspace")
on = ramble.main.RambleCommand("on")


def _restore_perms(path):
    if not os.path.exists(path) or os.path.islink(path):
        return
    if os.path.isdir(path):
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
    else:
        os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)


@pytest.mark.maybeslow
def test_stage_files_idempotent_rerun(mock_applications, workspace_name, tmp_path):
    src_dir = tmp_path / "upstream_dir"
    ro_sub = src_dir / "ro_sub"
    ro_sub.mkdir(parents=True)
    ro_file = ro_sub / "ro.txt"
    ro_file.write_text("v1", encoding="utf-8")
    os.chmod(ro_file, 0o444)
    os.chmod(ro_sub, 0o555)

    glob_dir = tmp_path / "glob_dir"
    (glob_dir / "RESTART").mkdir(parents=True)
    (glob_dir / "RESTART" / "r.nc").write_text("r1", encoding="utf-8")
    (glob_dir / "top.nml").write_text("top1", encoding="utf-8")

    single_glob_dir = tmp_path / "single_glob_dir"
    single_glob_dir.mkdir()
    (single_glob_dir / "conf.1").write_text("c1", encoding="utf-8")

    link_src = tmp_path / "link_src"
    link_src.mkdir()
    (link_src / "item.txt").write_text("item", encoding="utf-8")

    global_args = ["-w", workspace_name]
    ws = ramble.workspace.create(workspace_name)
    run_dir = os.path.join(ws.experiment_dir, "stage-files", "test", "generated")

    try:
        workspace(
            "manage",
            "experiments",
            "stage-files",
            "--wf",
            "test",
            "-v",
            "n_nodes=1",
            "-v",
            "processes_per_node=1",
            "-v",
            "batch_submit={execute_experiment}",
            "-v",
            f"src_dir={src_dir}",
            "-v",
            f"glob_dir={glob_dir}",
            "-v",
            f"single_glob_dir={single_glob_dir}",
            "-v",
            f"link_src={link_src}",
            "--default-variable-value",
            "1",
            global_args=global_args,
        )
        ws._re_read()
        workspace("setup", global_args=global_args)

        on(global_args=global_args)
        staged_overlay = os.path.join(run_dir, "staged_overlay")
        staged_replace = os.path.join(run_dir, "staged_replace")
        assert os.path.exists(os.path.join(staged_replace, "run_artifact.txt"))
        with open(os.path.join(staged_overlay, "extra.txt"), "w", encoding="utf-8") as f:
            f.write("keep")
        with open(os.path.join(staged_replace, "stale.txt"), "w", encoding="utf-8") as f:
            f.write("stale")

        # Update upstream read-only file before Run 2
        os.chmod(ro_sub, 0o755)
        os.chmod(ro_file, 0o644)
        ro_file.write_text("v2", encoding="utf-8")
        os.chmod(ro_file, 0o444)
        os.chmod(ro_sub, 0o555)

        on(global_args=global_args)

        # Default overlay: no nested upstream_dir/, updated ro.txt, extra.txt preserved
        assert not os.path.exists(os.path.join(staged_overlay, "upstream_dir"))
        assert os.path.exists(os.path.join(staged_overlay, "extra.txt"))
        with open(os.path.join(staged_overlay, "ro_sub", "ro.txt"), encoding="utf-8") as f:
            assert f.read() == "v2"

        # Explicit replace=True: no nested upstream_dir/, stale.txt removed, updated ro.txt
        assert not os.path.exists(os.path.join(staged_replace, "upstream_dir"))
        assert not os.path.exists(os.path.join(staged_replace, "stale.txt"))
        with open(os.path.join(staged_replace, "ro_sub", "ro.txt"), encoding="utf-8") as f:
            assert f.read() == "v2"

        # Glob into {experiment_run_dir} preserved execute_experiment and RESTART/
        assert os.path.exists(os.path.join(run_dir, "execute_experiment"))
        assert os.path.isfile(os.path.join(run_dir, "RESTART", "r.nc"))
        assert not os.path.exists(os.path.join(run_dir, "RESTART", "RESTART"))
        assert os.path.isfile(os.path.join(run_dir, "top.nml"))

        # Single-file glob staged as a file, not a directory
        assert os.path.isfile(os.path.join(run_dir, "conf"))

        # Symlink target replaced without polluting link_src
        linked_dir = os.path.join(run_dir, "linked_dir")
        assert os.path.islink(linked_dir)
        assert os.listdir(link_src) == ["item.txt"]
    finally:
        _restore_perms(str(src_dir))
        _restore_perms(run_dir)
