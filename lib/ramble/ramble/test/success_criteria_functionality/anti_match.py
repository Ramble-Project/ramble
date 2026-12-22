# Copyright 2022-2026 The Ramble Authors
#
# Licensed under the Apache License, Version 2.0 <LICENSE-APACHE or
# https://www.apache.org/licenses/LICENSE-2.0> or the MIT license
# <LICENSE-MIT or https://opensource.org/licenses/MIT>, at your
# option. This file may not be copied, modified, or distributed
# except according to those terms.

import os

from ramble.main import RambleCommand
from ramble.util import json_util

workspace = RambleCommand("workspace")


def test_anti_match_criteria(make_workspace_from_config, mock_applications):
    test_config = """
ramble:
  variables:
    mpi_command: ''
    batch_submit: '{execute_experiment}'
    processes_per_node: '1'
  applications:
    basic:
      success_criteria:
      - name: anti_match_criterion
        mode: string
        anti_match: 'Error:'
      workloads:
        test_wl:
          experiments:
            exp_pass:
              variables:
                n_nodes: '1'
            exp_fail:
              variables:
                n_nodes: '1'
"""
    ws, ws_name = make_workspace_from_config(test_config)
    global_args = ["-w", ws_name]

    workspace("setup", "--dry-run", global_args=global_args)

    pass_out = os.path.join(ws.experiment_dir, "basic", "test_wl", "exp_pass", "exp_pass.out")
    with open(pass_out, "w", encoding="utf-8") as f:
        f.write("1.2seconds\n")

    fail_out = os.path.join(ws.experiment_dir, "basic", "test_wl", "exp_fail", "exp_fail.out")
    with open(fail_out, "w", encoding="utf-8") as f:
        f.write("1.2seconds\nError: invalid result\n")

    workspace("analyze", "-f", "json", global_args=global_args)

    with open(os.path.join(ws.results_dir, "results.latest.json"), encoding="utf-8") as f:
        results = json_util.load(f)

    by_name = {exp["name"]: exp for exp in results["experiments"]}
    assert by_name["basic.test_wl.exp_pass"]["EXPERIMENT_STATUS"] == "SUCCESS"
    assert by_name["basic.test_wl.exp_pass"]["CONTEXTS"][0]["foms"][0]["value"] == "1.2"
    assert (
        by_name["basic.test_wl.exp_pass"]["SUCCESS_CRITERIA"][
            "config::experiment::anti_match_criterion"
        ]
        == "PASSED"
    )

    assert by_name["basic.test_wl.exp_fail"]["EXPERIMENT_STATUS"] == "FAILED"
    assert (
        by_name["basic.test_wl.exp_fail"]["SUCCESS_CRITERIA"][
            "config::experiment::anti_match_criterion"
        ]
        == "FAILED"
    )
