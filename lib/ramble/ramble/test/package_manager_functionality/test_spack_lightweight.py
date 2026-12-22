# Copyright 2022-2026 The Ramble Authors
#
# Licensed under the Apache License, Version 2.0 <LICENSE-APACHE or
# https://www.apache.org/licenses/LICENSE-2.0> or the MIT license
# <LICENSE-MIT or https://opensource.org/licenses/MIT>, at your
# option. This file may not be copied, modified, or distributed
# except according to those terms.

import importlib.util
import os

import pytest

import ramble.repository
import ramble.util.command_runner
import ramble.util.ramble_yaml as ryaml
from ramble.test.mock_spack_runner import MockSpackRunner


def test_spack_lightweight_runner_error(monkeypatch):
    """Test that SpackRunner handles RunnerError when spack is not found"""
    # We want to force a RunnerError in SpackRunner.__init__
    # The error comes from CommandRunner when the command is not in path.
    orig_init = ramble.util.command_runner.CommandRunner.__init__

    def mock_init(self, name=None, command=None, **kwargs):
        if command == "spack" or name == "spack":
            raise ramble.util.command_runner.RunnerError("Command spack not found")
        orig_init(self, name=name, command=command, **kwargs)

    monkeypatch.setattr(ramble.util.command_runner.CommandRunner, "__init__", mock_init)

    spec = importlib.util.spec_from_file_location(
        "spack_lightweight",
        "var/ramble/repos/builtin/package_managers/spack-lightweight/package_manager.py",
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    SpackRunner = module.SpackRunner

    runner = SpackRunner(shell="bash", dry_run=False, env=None)

    assert runner.spack is None
    assert runner.installer is None
    assert runner.concretizer is None
    assert runner.spack_dir == os.path.join("missing", "path")
    assert runner.get_version() is None

    runner.env_path = "/tmp/fake/env"
    runner.activate()
    assert runner.active is True
    runner.deactivate()
    assert runner.active is False

    runner_csh = SpackRunner(shell="csh", dry_run=False, env=None)
    assert runner_csh.shell == "csh"
    assert runner_csh.spack is None

    runner_fish = SpackRunner(shell="fish", dry_run=False, env=None)
    assert runner_fish.shell == "fish"
    assert runner_fish.spack is None

    runner_tcsh = SpackRunner(shell="tcsh", dry_run=False, env=None)
    assert runner_tcsh.shell == "tcsh"
    assert runner_tcsh.spack is None

    runner_unknown = SpackRunner(shell="unknown", dry_run=False, env=None)
    assert runner_unknown.shell == "unknown"
    assert runner_unknown.spack is None


@pytest.mark.parametrize("pm_name", ["spack", "spack-lightweight", "spack_lightweight"])
def test_mock_spack_runner_fixture(mock_spack_runner, pm_name):
    """Verify mock_spack_runner patches both sys.modules and repo-loaded spack-lightweight."""
    pm = ramble.repository.get(pm_name, object_type=ramble.repository.ObjectTypes.package_managers)
    assert isinstance(pm.runner, mock_spack_runner)


def test_mock_spack_runner_fixture_spack_pip(mock_spack_runner):
    """Verify mock_spack_runner patches the Spack runner used by spack-pip."""
    pm = ramble.repository.get(
        "spack-pip", object_type=ramble.repository.ObjectTypes.package_managers
    )
    assert isinstance(pm.spack_mgr.runner, mock_spack_runner)


def test_mock_spack_runner_fixture_non_builtin_repo(mock_spack_runner, tmpdir):
    """Verify custom repo overriding spack-lightweight without SpackRunner does not error."""
    repo_root = tmpdir.mkdir("custom_repo")
    repo_root.join("repo.yaml").write("repo:\n  namespace: custom_spack_test\n")
    pm_dir = repo_root.mkdir("package_managers").mkdir("spack-lightweight")
    pm_dir.join("package_manager.py").write(
        "from ramble.pkg_man.builtin.spack_lightweight import (\n"
        "    SpackLightweight as BaseSpackLightweight,\n"
        ")\n\n"
        "class SpackLightweight(BaseSpackLightweight):\n"
        "    pass\n"
    )

    repo = ramble.repository.Repo(
        str(repo_root), object_type=ramble.repository.ObjectTypes.package_managers
    )
    pm = repo.get("spack-lightweight")
    assert isinstance(pm.runner, mock_spack_runner)


def test_mock_spack_runner_stage_env_and_helpers(tmpdir):
    """Verify MockSpackRunner YAML staging, cleanup, and helper methods."""
    runner = MockSpackRunner()
    ws_env_empty = str(tmpdir.join("empty_env"))

    empty_stage = runner.create_stage_env()
    assert os.path.isdir(empty_stage)
    runner.migrate_stage_env(empty_stage, ws_env_empty)
    assert not os.path.exists(empty_stage)
    with open(os.path.join(ws_env_empty, "spack.yaml"), encoding="utf-8") as f:
        empty_data = ryaml.load_config(f)
    assert empty_data == {"spack": {"specs": []}}

    spec_special = 'gromacs@2022.1 cflags="-O2: -g"'
    runner.add_spec("intel-oneapi-vtune")
    runner.add_spec(spec_special)
    stage_dir = runner.create_stage_env()
    runner.copy_from_external_env("/fake/external", stage_dir)
    runner.add_config_file("/fake/config.yaml", stage_path=stage_dir)

    ws_env = str(tmpdir.join("populated_env"))
    runner.migrate_stage_env(stage_dir, ws_env)
    assert not os.path.exists(stage_dir)
    with open(os.path.join(ws_env, "spack.yaml"), encoding="utf-8") as f:
        data = ryaml.load_config(f)
    assert data == {"spack": {"specs": [spec_special, "intel-oneapi-vtune"]}}

    assert runner.get_package_path("gromacs@2022.1 +mpi") == ("gromacs", "/path/to/gromacs")
    assert runner.get_package_path("zlib") == ("zlib", "/path/to/zlib")
    assert runner.get_package_path("") == ("zlib", "/path/to/zlib")
    assert runner.generate_deactivate_command() == []
