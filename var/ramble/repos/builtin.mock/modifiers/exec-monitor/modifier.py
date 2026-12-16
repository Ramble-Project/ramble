# Copyright 2022-2026 The Ramble Authors
#
# Licensed under the Apache License, Version 2.0 <LICENSE-APACHE or
# https://www.apache.org/licenses/LICENSE-2.0> or the MIT license
# <LICENSE-MIT or https://opensource.org/licenses/MIT>, at your
# option. This file may not be copied, modified, or distributed
# except according to those terms.

from ramble.modkit import *


class ExecMonitor(BasicModifier):
    """Mock modifier to test executable_monitor directive."""

    name = "exec-monitor"

    mode("multi", description="Apply multiple monitors with special names")
    mode("filtered", description="Apply regex-filtered monitor once")
    mode("timeout", description="Apply monitor with INT and 1s kill timeout")
    mode("dynamic", description="Apply monitor with callable command")
    default_mode("multi")

    modifier_variable(
        "monitor_cmd",
        default="echo timeout",
        description="Command for the timeout monitor mode",
        mode="timeout",
    )

    modifier_variable(
        "dynamic_cmd",
        default="",
        description="Command returned by the callable monitor mode",
        mode="dynamic",
    )

    executable_monitor(
        "disk-watcher",
        command="echo disk",
        when=["exec-monitor_mode=multi"],
    )

    executable_monitor(
        "1st_watcher",
        command="echo first",
        log="{experiment_run_dir}/custom_{executable_name}_{hostname}.log",
        when=["exec-monitor_mode=multi"],
    )

    executable_monitor(
        "only-write-log",
        command="echo filtered",
        executable_name_regex="write-log",
        usage_filter="once",
        when=["exec-monitor_mode=filtered"],
    )

    executable_monitor(
        "timeout-watcher",
        command="{monitor_cmd}",
        stop_signal="INT",
        kill_timeout=1,
        when=["exec-monitor_mode=timeout"],
    )

    def _dynamic_command(self, exe_name, exe, app_inst=None):
        cmd = self.expander.expand_var_name("dynamic_cmd")
        return cmd if cmd and cmd != "None" else ""

    executable_monitor(
        "dynamic-watcher",
        command=_dynamic_command,
        when=["exec-monitor_mode=dynamic"],
    )
