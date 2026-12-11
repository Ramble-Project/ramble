# Copyright 2022-2026 The Ramble Authors
#
# Licensed under the Apache License, Version 2.0 <LICENSE-APACHE or
# https://www.apache.org/licenses/LICENSE-2.0> or the MIT license
# <LICENSE-MIT or https://opensource.org/licenses/MIT>, at your
# option. This file may not be copied, modified, or distributed
# except according to those terms.

import os

import pytest

from ramble.main import RambleCommand

pytestmark = pytest.mark.usefixtures(
    "mutable_config",
    "mutable_mock_workspace_path",
)

workspace = RambleCommand("workspace")


@pytest.mark.maybeslow
def test_analyze_upload(make_workspace_from_config):
    test_config = """
ramble:
  config:
    upload:
      uri: fake-dataset
      type: PrintOnly
  variables:
    mpi_command: ''
    batch_submit: 'batch_submit {execute_experiment}'
    processes_per_node: '1'
    n_ranks: '{n_nodes}*{processes_per_node}'
  applications:
    hostname:
      workloads:
        local:
          experiments:
            test:
              variables:
                n_nodes: '1'
  software:
    packages: {}
    environments: {}
"""
    ws, ws_name = make_workspace_from_config(test_config)

    workspace("setup", "--dry-run", global_args=["-w", ws_name])
    exp_out = os.path.join(ws.experiment_dir, "hostname", "local", "test", "test.out")
    with open(exp_out, "w", encoding="utf-8") as f:
        f.write("test-user.c.googlers.com\n")

    workspace("analyze", "--upload", global_args=["-w", ws_name])

    analyze_log = os.path.join(ws.log_dir, "analyze.latest.out")

    with open(analyze_log, encoding="utf-8") as f:
        content = f.read()
        assert "Uploading results to fake-dataset" in content
        assert "The PrintOnly uploader only logs" in content
        assert "1 experiment(s) would be uploaded" in content
        assert "1 fom(s) would be uploaded" in content
        assert "test-user.c.googlers.com" in content


@pytest.mark.maybeslow
@pytest.mark.parametrize(
    "analyze_flags,expected_exp_names,expected_fom_kind,expected_note",
    [
        pytest.param(
            ["--summary-only"],
            ["basic.test_wl.test"],
            "summary",
            "Note: --summary-only only applies to dumped result files; "
            "the full workspace results are still being uploaded.",
            id="summary_only",
        ),
        pytest.param(
            ["--fom-origin-types", "application"],
            ["basic.test_wl.test", "basic.test_wl.test.1", "basic.test_wl.test.2"],
            "application",
            "Note: --fom-origin-types only applies to dumped result files; "
            "the full workspace results are still being uploaded.",
            id="fom_origin_types",
        ),
        pytest.param(
            ["--summary-only", "--fom-origin-types", "nonexistent"],
            ["basic.test_wl.test"],
            "none",
            "Note: --summary-only and --fom-origin-types only apply to dumped result files; "
            "the full workspace results are still being uploaded.",
            id="summary_only_and_fom_origin_types",
        ),
    ],
)
def test_analyze_upload_with_filters_and_real_software_info(
    mock_applications,
    workspace_name,
    analyze_flags,
    expected_exp_names,
    expected_fom_kind,
    expected_note,
):
    """Verify --upload with --summary-only and --fom-origin-types handles real
    SoftwareInfo subclasses cleanly: dumped files stay filtered while uploads
    push the full workspace results.
    """
    import ramble.config
    import ramble.util.stats
    import ramble.workspace
    from ramble.util import json_util

    ws = ramble.workspace.create(workspace_name)
    global_args = ["-w", workspace_name]

    workspace(
        "manage",
        "experiments",
        "basic",
        "--wf",
        "test_wl",
        "-e",
        "test",
        "-V",
        "package_manager=user-managed",
        "-v",
        "n_nodes=1",
        "-v",
        "processes_per_node=1",
        "-v",
        "n_ranks=1",
        "-v",
        "mpi_command=",
        "-v",
        "batch_submit=batch_submit {execute_experiment}",
        "--default-variable-value",
        "1",
        global_args=global_args,
    )
    workspace(
        "manage",
        "software",
        "--package-name",
        "my_pkg",
        "--package-spec",
        "my_pkg@1.3.1",
        global_args=global_args,
    )
    workspace(
        "manage",
        "software",
        "--environment-name",
        "basic",
        "--environment-packages",
        "my_pkg",
        global_args=global_args,
    )

    upload_cfg = {"uri": "fake-dataset", "type": "PrintOnly"}
    analyze_log = os.path.join(ws.log_dir, "analyze.latest.out")
    results_json = os.path.join(ws.results_dir, "results.latest.json")

    # 2 repeat summary FOMs (n_total_repeats, n_successful_repeats) + numeric stats
    summary_fom_count = 2 + sum(
        1
        for stat in ramble.util.stats.all_stats
        if stat.report([10.0, 20.0], "s")[0] != ramble.util.stats.NA
    )
    total_fom_count = summary_fom_count + 2
    expected_dumped_foms = {
        "summary": summary_fom_count,
        "application": 2,
        "none": 0,
    }[expected_fom_kind]

    with ramble.config.override("config:n_repeats", "2"):
        workspace("setup", "--dry-run", global_args=global_args)

        for idx, val in [(1, "10.0"), (2, "20.0")]:
            exp_out = os.path.join(
                ws.experiment_dir, "basic", "test_wl", f"test.{idx}", f"test.{idx}.out"
            )
            with open(exp_out, "w", encoding="utf-8") as f:
                f.write(f"{val} seconds\n")

        with ramble.config.override("config:upload", upload_cfg):
            workspace("analyze", "-f", "json", *analyze_flags, "--upload", global_args=global_args)

    with open(results_json, encoding="utf-8") as f:
        dumped_json = json_util.load(f)
    assert sorted(e["name"] for e in dumped_json["experiments"]) == sorted(expected_exp_names)
    dumped_fom_count = sum(
        len(ctx["foms"]) for e in dumped_json["experiments"] for ctx in e["CONTEXTS"]
    )
    assert dumped_fom_count == expected_dumped_foms
    if expected_dumped_foms == 0:
        assert all(e["CONTEXTS"] == [] for e in dumped_json["experiments"])

    with open(analyze_log, encoding="utf-8") as f:
        content = f.read()
    assert expected_note in content
    assert "3 experiment(s) would be uploaded" in content
    assert f"{total_fom_count} fom(s) would be uploaded" in content
    assert "2 software package(s) would be uploaded" in content
    assert "'name': 'my_pkg'" in content
    assert "'version': '1.3.1'" in content
    assert "summary::" in content


@pytest.mark.maybeslow
def test_analyze_upload_summary_only_no_repeats(mock_applications, workspace_name):
    """--summary-only --upload with no repeated experiments keeps JSON empty
    while still uploading the full non-repeat experiment and its SoftwareInfo.
    """
    import ramble.config
    import ramble.workspace
    from ramble.util import json_util

    ws = ramble.workspace.create(workspace_name)
    global_args = ["-w", workspace_name]

    workspace(
        "manage",
        "experiments",
        "basic",
        "--wf",
        "test_wl",
        "-e",
        "test",
        "-V",
        "package_manager=user-managed",
        "--default-variable-value",
        "1",
        global_args=global_args,
    )
    workspace(
        "manage",
        "software",
        "--package-name",
        "my_pkg",
        "--package-spec",
        "my_pkg@2.0.0",
        global_args=global_args,
    )
    workspace(
        "manage",
        "software",
        "--environment-name",
        "basic",
        "--environment-packages",
        "my_pkg",
        global_args=global_args,
    )
    workspace("setup", "--dry-run", global_args=global_args)

    exp_out = os.path.join(ws.experiment_dir, "basic", "test_wl", "test", "test.out")
    with open(exp_out, "w", encoding="utf-8") as f:
        f.write("5.0 seconds\n")

    with ramble.config.override("config:upload", {"uri": "fake-dataset", "type": "PrintOnly"}):
        workspace("analyze", "-f", "json", "--summary-only", "--upload", global_args=global_args)

    results_json = os.path.join(ws.results_dir, "results.latest.json")
    with open(results_json, encoding="utf-8") as f:
        assert json_util.load(f)["experiments"] == []

    analyze_log = os.path.join(ws.log_dir, "analyze.latest.out")
    with open(analyze_log, encoding="utf-8") as f:
        content = f.read()
    assert "1 experiment(s) would be uploaded" in content
    assert "1 fom(s) would be uploaded" in content
    assert "1 software package(s) would be uploaded" in content
    assert "'name': 'my_pkg'" in content
    assert "'version': '2.0.0'" in content
