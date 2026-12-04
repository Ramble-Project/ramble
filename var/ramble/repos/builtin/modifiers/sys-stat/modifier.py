# Copyright 2022-2026 The Ramble Authors
#
# Licensed under the Apache License, Version 2.0 <LICENSE-APACHE or
# https://www.apache.org/licenses/LICENSE-2.0> or the MIT license
# <LICENSE-MIT or https://opensource.org/licenses/MIT>, at your
# option. This file may not be copied, modified, or distributed
# except according to those terms.

from ramble.modkit import *


class SysStat(BasicModifier):
    """Define a modifier for capturing system metrics.

    Example usage: Below is a ramble config that outputs iostat every 5s
    for the duration of the sleep application.
    ```
    ramble:
      variants:
        package_manager: spack
      variables:
        apply_sampler_exe_regex: 'sleep'
        sampler_cmd: 'iostat -xzt 5'
        processes_per_node: 1
        n_nodes: 1
        mpi_command: ''
        batch_submit: '{execute_experiment}'
    applications:
      sleep:
        workloads:
          sleep:
            experiments:
              test1:
                variables:
                  sleep_seconds: 6
    software:
      packages:
        sysstat:
          pkg_spec: sysstat
      environments:
        hostname:
          packages:
          - sysstat
    modifiers:
    - name: sys-stat
    ```
    """

    name = "sys-stat"

    tags("system-info", "performance-analysis")

    mode(
        "custom",
        description="Use user-defined collection command during program run",
    )
    default_mode("custom")

    # sysstat contains common tools such as mpstat and iostat
    with when("package_manager_family=spack"):
        software_spec(
            "sysstat",
            pkg_spec="sysstat",
        )

        required_package("sysstat")

    archive_pattern("{experiment_run_dir}/sampler_*")

    modifier_variable(
        "apply_sampler_exe_regex",
        default="",
        description="Apply the sampler when exe_name matches with the regex",
        mode="custom",
    )

    modifier_variable(
        "sampler_cmd",
        default="mpstat 10",
        description="Apply the sampler when exec_name matches with the regex",
        mode="custom",
    )

    executable_monitor(
        "sampler",
        command="{sampler_cmd}",
        executable_name_regex="{apply_sampler_exe_regex}",
    )
