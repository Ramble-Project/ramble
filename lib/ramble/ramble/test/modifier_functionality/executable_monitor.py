# Copyright 2022-2026 The Ramble Authors
#
# Licensed under the Apache License, Version 2.0 <LICENSE-APACHE or
# https://www.apache.org/licenses/LICENSE-2.0> or the MIT license
# <LICENSE-MIT or https://opensource.org/licenses/MIT>, at your
# option. This file may not be copied, modified, or distributed
# except according to those terms.

import os
import re
import subprocess
import time

import pytest

import ramble.config
import ramble.expander
import ramble.repository
import ramble.workspace
from ramble.main import RambleCommand

workspace = RambleCommand("workspace")
config = RambleCommand("config")
info = RambleCommand("info")


def _wait_for_pid_file(pid_file, proc=None, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if os.path.isfile(pid_file):
            with open(pid_file, encoding="utf-8") as f:
                content = f.read().strip()
            if content.isdigit():
                return int(content)
        if proc is not None and proc.poll() is not None:
            stderr = proc.stderr.read() if proc.stderr else ""
            raise AssertionError(
                f"Process exited early (rc={proc.returncode}) before creating {pid_file}: {stderr}"
            )
        time.sleep(0.05)
    raise AssertionError(f"Timed out waiting for PID file {pid_file}")


def _wait_for_pid_exit(pid, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        res = subprocess.run(
            ["ps", "-o", "stat=", "-p", str(pid)],
            capture_output=True,
            text=True,
            check=False,
        )
        stat = res.stdout.strip()
        if res.returncode != 0 or not stat or stat.startswith("Z"):
            return True
        time.sleep(0.05)
    return False


@pytest.mark.parametrize("regex_val,expect_monitor", [("sleep", True), ("", False)])
def test_sys_stat_executable_monitor(
    mutable_mock_workspace_path,
    workspace_name,
    regex_val,
    expect_monitor,
):
    global_args = ["-w", workspace_name]

    with ramble.workspace.create(workspace_name) as ws:
        ws.write()

        workspace(
            "manage",
            "experiments",
            "sleep",
            "--wf",
            "sleep",
            "-v",
            "n_ranks=1",
            "-v",
            "n_nodes=1",
            "-v",
            "processes_per_node=1",
            "-v",
            "mpi_command=",
            "-v",
            "sleep_seconds=1",
            "-v",
            "sysstat_path=/usr",
            "-v",
            f"apply_sampler_exe_regex={regex_val}",
            "-v",
            "sampler_cmd=echo sampling",
            global_args=global_args,
        )

        workspace(
            "manage",
            "modifiers",
            "--add",
            "--scope",
            "workspace",
            "--name",
            "sys-stat",
            global_args=global_args,
        )

        ws._re_read()
        workspace("setup", "--dry-run", global_args=global_args)

        exec_path = os.path.join(
            ws.experiment_dir, "sleep", "sleep", "generated", "execute_experiment"
        )
        assert os.path.isfile(exec_path)

        with open(exec_path, encoding="utf-8") as f:
            script = f.read()

        if expect_monitor:
            assert 'sys_stat__sampler_log="' in script
            assert "sampler_sleep_`uname -n`.out" in script
            assert 'echo sampling > "$sys_stat__sampler_log" 2>&1 &' in script
            assert "sys_stat__sampler_pid=$!" in script
            assert "_ramble_stop_sys_stat__sampler() {" in script
            assert (
                '_ramble_monitor_cleanups="${_ramble_monitor_cleanups:-}'
                ' _ramble_stop_sys_stat__sampler"' in script
            )
            assert "trap 'for _fn in $_ramble_monitor_cleanups;" in script
            assert "trap 'exit 130' INT" in script
            assert "trap 'exit 143' TERM" in script
            assert 'kill -TERM "$_pid" 2>/dev/null || true' in script
            assert "\n_ramble_stop_sys_stat__sampler\n" in script
        else:
            assert "sys_stat__sampler_log=" not in script
            assert "_ramble_monitor_cleanups" not in script


def test_executable_monitor_multi_and_sanitization(
    mutable_mock_workspace_path,
    mock_applications,
    mock_modifiers,
    workspace_name,
):
    global_args = ["-w", workspace_name]

    with ramble.workspace.create(workspace_name) as ws:
        ws.write()

        workspace(
            "manage",
            "experiments",
            "basic",
            "--wf",
            "working_wl",
            "-v",
            "n_ranks=1",
            "-v",
            "n_nodes=1",
            global_args=global_args,
        )

        workspace(
            "manage",
            "modifiers",
            "--add",
            "--scope",
            "workspace",
            "--name",
            "exec-monitor",
            "--mode",
            "multi",
            global_args=global_args,
        )

        ws._re_read()
        workspace("setup", "--dry-run", global_args=global_args)

        exec_path = os.path.join(
            ws.experiment_dir, "basic", "working_wl", "generated", "execute_experiment"
        )
        with open(exec_path, encoding="utf-8") as f:
            script = f.read()

        assert "exec_monitor__disk_watcher_log=" in script
        assert "disk-watcher_echo_`uname -n`.out" in script
        assert "exec_monitor__disk_watcher_pid=$!" in script
        assert "_ramble_stop_exec_monitor__disk_watcher() {" in script
        assert (
            '_ramble_monitor_cleanups="${_ramble_monitor_cleanups:-}'
            ' _ramble_stop_exec_monitor__disk_watcher"' in script
        )
        assert "\n_ramble_stop_exec_monitor__disk_watcher\n" in script

        assert "exec_monitor__1st_watcher_log=" in script
        assert "custom_echo_`uname -n`.log" in script
        assert "exec_monitor__1st_watcher_pid=$!" in script
        assert "_ramble_stop_exec_monitor__1st_watcher() {" in script
        assert (
            '_ramble_monitor_cleanups="${_ramble_monitor_cleanups:-}'
            ' _ramble_stop_exec_monitor__1st_watcher"' in script
        )
        assert "\n_ramble_stop_exec_monitor__1st_watcher\n" in script


def test_executable_monitor_regex_does_not_consume_once(
    mutable_mock_workspace_path,
    mock_applications,
    mock_modifiers,
    workspace_name,
):
    global_args = ["-w", workspace_name]

    with ramble.workspace.create(workspace_name) as ws:
        ws.write()

        workspace(
            "manage",
            "experiments",
            "fom-log-path",
            "--wf",
            "test",
            "-v",
            "n_ranks=1",
            "-v",
            "n_nodes=1",
            global_args=global_args,
        )

        workspace(
            "manage",
            "modifiers",
            "--add",
            "--scope",
            "workspace",
            "--name",
            "exec-monitor",
            "--mode",
            "filtered",
            global_args=global_args,
        )

        ws._re_read()
        workspace("setup", "--dry-run", global_args=global_args)

        exec_path = os.path.join(
            ws.experiment_dir, "fom-log-path", "test", "generated", "execute_experiment"
        )
        with open(exec_path, encoding="utf-8") as f:
            script = f.read()

        # First executable (write-fom) must not consume usage_filter="once";
        # second executable (write-log) must receive the monitor.
        assert "only-write-log_write-fom_" not in script
        assert "only-write-log_write-log_`uname -n`.out" in script
        assert script.count("exec_monitor__only_write_log_pid=$!") == 1


def test_executable_monitor_non_sh_shell_skips_trap(
    mutable_mock_workspace_path,
    mock_applications,
    mock_modifiers,
    workspace_name,
):
    global_args = ["-w", workspace_name]

    with ramble.config.override("config:shell", "fish"):
        with ramble.workspace.create(workspace_name) as ws:
            ws.write()

            workspace(
                "manage",
                "experiments",
                "basic",
                "--wf",
                "working_wl",
                "-v",
                "n_ranks=1",
                "-v",
                "n_nodes=1",
                global_args=global_args,
            )

            workspace(
                "manage",
                "modifiers",
                "--add",
                "--scope",
                "workspace",
                "--name",
                "exec-monitor",
                "--mode",
                "multi",
                global_args=global_args,
            )

            ws._re_read()
            workspace("setup", "--dry-run", global_args=global_args)

            exec_path = os.path.join(
                ws.experiment_dir, "basic", "working_wl", "generated", "execute_experiment"
            )
            with open(exec_path, encoding="utf-8") as f:
                script = f.read()

            assert "exec_monitor__disk_watcher_pid=$last_pid" in script
            assert "(uname -n)" in script
            assert "trap " not in script
            assert "_ramble_stop_" not in script
            assert 'kill -TERM "$exec_monitor__disk_watcher_pid" 2>/dev/null || true' in script


@pytest.mark.parametrize("use_sudo", [True, False])
def test_perf_executable_monitor(
    mutable_mock_workspace_path,
    workspace_name,
    use_sudo,
):
    global_args = ["-w", workspace_name]

    with ramble.workspace.create(workspace_name) as ws:
        ws.write()

        workspace(
            "manage",
            "experiments",
            "sleep",
            "--wf",
            "sleep",
            "-v",
            "n_ranks=1",
            "-v",
            "n_nodes=1",
            "-v",
            "processes_per_node=1",
            "-v",
            "mpi_command=",
            "-v",
            "sleep_seconds=1",
            "-v",
            "perf_events=cycles,instructions",
            "-v",
            "perf_metrics=TopdownL1",
            global_args=global_args,
        )

        config("add", f"variants:use_sudo:{str(use_sudo).lower()}", global_args=global_args)

        workspace(
            "manage",
            "modifiers",
            "--add",
            "--scope",
            "workspace",
            "--name",
            "perf",
            global_args=global_args,
        )

        ws._re_read()
        workspace("setup", "--dry-run", global_args=global_args)

        exec_path = os.path.join(
            ws.experiment_dir, "sleep", "sleep", "generated", "execute_experiment"
        )
        with open(exec_path, encoding="utf-8") as f:
            script = f.read()

        assert 'perf__perf_log="' in script
        assert "perf_generated_`uname -n`.out" in script
        assert "_ramble_stop_perf__perf() {" in script
        assert (
            '_ramble_monitor_cleanups="${_ramble_monitor_cleanups:-} _ramble_stop_perf__perf"'
            in script
        )
        assert "sleep 2" in script
        assert "\n_ramble_stop_perf__perf\n" in script

        if use_sudo:
            assert (
                "sudo perf stat -a -e cycles,instructions -M 'TopdownL1'"
                ' > "$perf__perf_log" 2>&1 &' in script
            )
            assert 'sudo kill -INT "$_pid" 2>/dev/null || true' in script
            assert 'sudo kill -KILL "$_pid" 2>/dev/null || true' in script
        else:
            assert (
                "perf stat -a -e cycles,instructions -M 'TopdownL1'"
                ' > "$perf__perf_log" 2>&1 &' in script
            )
            assert "sudo perf" not in script
            assert "sudo kill" not in script
            assert 'kill -INT "$_pid" 2>/dev/null || true' in script
            assert 'kill -KILL "$_pid" 2>/dev/null || true' in script

    info_out = info("--type", "modifiers", "-v", "perf", "--attributes", "executable_monitors")
    assert "command: _perf_command()" in info_out
    assert "<function" not in info_out


def test_perf_executable_monitor_omits_unset_flags(
    mutable_mock_workspace_path,
    workspace_name,
):
    global_args = ["-w", workspace_name]

    with ramble.workspace.create(workspace_name) as ws:
        ws.write()

        workspace(
            "manage",
            "experiments",
            "sleep",
            "--wf",
            "sleep",
            "-v",
            "n_ranks=1",
            "-v",
            "n_nodes=1",
            "-v",
            "processes_per_node=1",
            "-v",
            "mpi_command=",
            "-v",
            "sleep_seconds=1",
            "-v",
            "perf_events=",
            "-v",
            "perf_metrics=",
            global_args=global_args,
        )

        workspace(
            "manage",
            "modifiers",
            "--add",
            "--scope",
            "workspace",
            "--name",
            "perf",
            global_args=global_args,
        )

        ws._re_read()
        workspace("setup", "--dry-run", global_args=global_args)

        exec_path = os.path.join(
            ws.experiment_dir, "sleep", "sleep", "generated", "execute_experiment"
        )
        with open(exec_path, encoding="utf-8") as f:
            script = f.read()

        assert 'sudo perf stat -a > "$perf__perf_log" 2>&1 &' in script
        assert " -e " not in script
        assert " -M " not in script


@pytest.mark.parametrize(
    "dynamic_cmd,expect_monitor",
    [("", False), ("echo host-{hostname}", True)],
)
def test_executable_monitor_callable_skip_and_hostname_in_command(
    mutable_mock_workspace_path,
    mock_applications,
    mock_modifiers,
    workspace_name,
    dynamic_cmd,
    expect_monitor,
):
    global_args = ["-w", workspace_name]

    with ramble.workspace.create(workspace_name) as ws:
        ws.write()

        workspace(
            "manage",
            "experiments",
            "basic",
            "--wf",
            "working_wl",
            "-v",
            "n_ranks=1",
            "-v",
            "n_nodes=1",
            "-v",
            f"dynamic_cmd={dynamic_cmd}",
            global_args=global_args,
        )

        workspace(
            "manage",
            "modifiers",
            "--add",
            "--scope",
            "workspace",
            "--name",
            "exec-monitor",
            "--mode",
            "dynamic",
            global_args=global_args,
        )

        ws._re_read()
        workspace("setup", "--dry-run", global_args=global_args)

        exec_path = os.path.join(
            ws.experiment_dir, "basic", "working_wl", "generated", "execute_experiment"
        )
        with open(exec_path, encoding="utf-8") as f:
            script = f.read()

        if expect_monitor:
            assert 'echo host-`uname -n` > "$exec_monitor__dynamic_watcher_log" 2>&1 &' in script
            assert "_ramble_stop_exec_monitor__dynamic_watcher() {" in script
        else:
            assert "exec_monitor__dynamic_watcher_log=" not in script
            assert "_ramble_stop_exec_monitor__dynamic_watcher" not in script


@pytest.mark.parametrize("regex_val,expect_monitor", [("sleep", True), ("nomatch", False)])
def test_turbostat_executable_monitor(
    mutable_mock_workspace_path,
    workspace_name,
    regex_val,
    expect_monitor,
):
    global_args = ["-w", workspace_name]

    with ramble.workspace.create(workspace_name) as ws:
        ws.write()

        workspace(
            "manage",
            "experiments",
            "sleep",
            "--wf",
            "sleep",
            "-v",
            "n_ranks=1",
            "-v",
            "n_nodes=1",
            "-v",
            "processes_per_node=1",
            "-v",
            "mpi_command=",
            "-v",
            "sleep_seconds=1",
            "-v",
            f"apply_turbostat_exe_regex={regex_val}",
            "-v",
            "turbostat_interval=5",
            global_args=global_args,
        )

        workspace(
            "manage",
            "modifiers",
            "--add",
            "--scope",
            "workspace",
            "--name",
            "turbostat",
            global_args=global_args,
        )

        ws._re_read()
        workspace("setup", "--dry-run", global_args=global_args)

        exec_path = os.path.join(
            ws.experiment_dir, "sleep", "sleep", "generated", "execute_experiment"
        )
        with open(exec_path, encoding="utf-8") as f:
            script = f.read()

        if expect_monitor:
            header_line = 'echo "turbostat results for executable: sleep" >> "'
            assert header_line in script
            assert 'turbostat__turbostat_log="' in script
            assert script.index(header_line) < script.index('turbostat__turbostat_log="')
            assert 'sudo turbostat -S -i 5 >> "$turbostat__turbostat_log" 2>&1 &' in script
            assert "_ramble_stop_turbostat__turbostat() {" in script
            assert 'sudo kill -INT "$_pid" 2>/dev/null || true' in script
            assert 'pgrep -P "$_pid"' in script
            assert "kill -KILL" not in script
            assert "\n_ramble_stop_turbostat__turbostat\n" in script
        else:
            assert "turbostat results for executable:" not in script
            assert "turbostat__turbostat_log=" not in script
            assert "_ramble_stop_turbostat__turbostat" not in script


def test_executable_monitor_trap_cleans_up_on_sigterm_and_early_exit(
    mutable_mock_workspace_path,
    workspace_name,
    tmp_path,
):
    global_args = ["-w", workspace_name]
    pid_file = str(tmp_path / "monitor.pid")
    sampler_cmd = f"sh -c 'echo $$ > {pid_file}; while true; do sleep 0.2; done'"

    with ramble.workspace.create(workspace_name) as ws:
        ws.write()

        workspace(
            "manage",
            "experiments",
            "sleep",
            "--wf",
            "sleep",
            "-v",
            "n_ranks=1",
            "-v",
            "n_nodes=1",
            "-v",
            "processes_per_node=1",
            "-v",
            "mpi_command=",
            "-v",
            "sleep_seconds=1",
            "-v",
            "sysstat_path=/usr",
            "-v",
            "apply_sampler_exe_regex=sleep",
            "-v",
            f"sampler_cmd={sampler_cmd}",
            global_args=global_args,
        )

        workspace(
            "manage",
            "modifiers",
            "--add",
            "--scope",
            "workspace",
            "--name",
            "sys-stat",
            global_args=global_args,
        )

        ws._re_read()
        workspace("setup", global_args=global_args)

        exec_path = os.path.join(
            ws.experiment_dir, "sleep", "sleep", "generated", "execute_experiment"
        )
        assert os.path.isfile(exec_path)

        with open(exec_path, encoding="utf-8") as f:
            orig_script = f.read()

        # Strip the sleep app's Bash-4.0-only '&>>' redirection so the test runs
        # cleanly on macOS's default Bash 3.2 as well as Linux Bash 5.x.
        sleep_line_re = r"/usr/bin/time sleep \$SLEEP_TIME.*"

        # 1. Verify SIGTERM exits with 143 and cleans up the background monitor.
        sigterm_script = tmp_path / "sigterm_experiment.sh"
        sigterm_content, n_subs = re.subn(
            sleep_line_re,
            f"while [ ! -s '{pid_file}' ]; do sleep 0.05; done\nwhile true; do sleep 0.2; done",
            orig_script,
        )
        assert n_subs == 1
        sigterm_script.write_text(sigterm_content, encoding="utf-8")

        proc = subprocess.Popen(
            ["bash", str(sigterm_script)],
            stderr=subprocess.PIPE,
            text=True,
        )
        bg_pid = _wait_for_pid_file(pid_file, proc=proc)
        try:
            proc.terminate()
            rc = proc.wait(timeout=5)
            assert rc == 143
            assert _wait_for_pid_exit(bg_pid), f"Monitor PID {bg_pid} leaked after SIGTERM"
        finally:
            if proc.stderr:
                proc.stderr.close()
            try:
                os.kill(bg_pid, 9)
            except ProcessLookupError:
                pass

        # 2. Verify set -e early failure triggers EXIT trap and cleans up monitor.
        os.remove(pid_file)
        fail_script = tmp_path / "fail_experiment.sh"
        fail_content, n_subs = re.subn(
            sleep_line_re,
            f"set -e\nwhile [ ! -s '{pid_file}' ]; do sleep 0.05; done\nfalse",
            orig_script,
        )
        assert n_subs == 1
        fail_script.write_text(fail_content, encoding="utf-8")

        rc = subprocess.run(["bash", str(fail_script)], timeout=5, check=False).returncode
        assert rc != 0
        bg_pid = _wait_for_pid_file(pid_file)
        try:
            assert _wait_for_pid_exit(bg_pid), f"Monitor PID {bg_pid} leaked after early exit"
        finally:
            try:
                os.kill(bg_pid, 9)
            except ProcessLookupError:
                pass


def test_executable_monitor_child_cleanup_and_kill_timeout_live(
    mutable_mock_workspace_path,
    mock_applications,
    mock_modifiers,
    workspace_name,
    tmp_path,
):
    global_args = ["-w", workspace_name]
    parent_pid_file = str(tmp_path / "parent.pid")
    child_pid_file = str(tmp_path / "child.pid")
    # Ignore SIGINT to force the kill_timeout=1 KILL fallback, and spawn a child
    # process to verify guarded pgrep -P child cleanup.
    monitor_cmd = (
        f'sh -c \'trap "" INT; sleep 30 & child=$!; '
        f"echo $$ > {parent_pid_file}; echo $child > {child_pid_file}; wait'"
    )

    with ramble.workspace.create(workspace_name) as ws:
        ws.write()

        workspace(
            "manage",
            "experiments",
            "basic",
            "--wf",
            "working_wl",
            "-v",
            "n_ranks=1",
            "-v",
            "n_nodes=1",
            "-v",
            f"monitor_cmd={monitor_cmd}",
            global_args=global_args,
        )

        workspace(
            "manage",
            "modifiers",
            "--add",
            "--scope",
            "workspace",
            "--name",
            "exec-monitor",
            "--mode",
            "timeout",
            global_args=global_args,
        )

        ws._re_read()
        workspace("setup", global_args=global_args)

        exec_path = os.path.join(
            ws.experiment_dir, "basic", "working_wl", "generated", "execute_experiment"
        )
        with open(exec_path, encoding="utf-8") as f:
            orig_script = f.read()

        # Wait until both parent and child PID files are written before echo completes.
        ready_script = tmp_path / "timeout_experiment.sh"
        wait_cmd = (
            f"while [ ! -s '{parent_pid_file}' ] || [ ! -s '{child_pid_file}' ]; "
            "do sleep 0.05; done\n"
            'echo "0.25 seconds"'
        )
        ready_content, n_subs = re.subn(
            r'echo "0\.25 seconds"',
            wait_cmd,
            orig_script,
            count=1,
        )
        assert n_subs == 1
        ready_script.write_text(ready_content, encoding="utf-8")

        rc = subprocess.run(["bash", str(ready_script)], timeout=10, check=False).returncode
        assert rc == 0

        parent_pid = _wait_for_pid_file(parent_pid_file)
        child_pid = _wait_for_pid_file(child_pid_file)
        try:
            assert _wait_for_pid_exit(parent_pid), f"Parent PID {parent_pid} survived kill_timeout"
            assert _wait_for_pid_exit(child_pid), f"Child PID {child_pid} leaked after cleanup"
        finally:
            for pid in (child_pid, parent_pid):
                try:
                    os.kill(pid, 9)
                except ProcessLookupError:
                    pass


def test_executable_monitor_modifier_name_scoping(mock_modifiers):
    mod_type = ramble.repository.ObjectTypes.modifiers
    mod_cls = ramble.repository.paths[mod_type].get_obj_class("exec-monitor")

    mod_a = mod_cls("/not/a/path")
    mod_a.name = "mod-a"
    mod_a.expander = ramble.expander.Expander({}, None)

    mod_b = mod_cls("/not/a/path")
    mod_b.name = "mod-b"
    mod_b.expander = ramble.expander.Expander({}, None)

    pre_a, post_a = mod_a.build_executable_monitor("sleep", "monitor", "echo a")
    pre_b, post_b = mod_b.build_executable_monitor("sleep", "monitor", "echo b")

    script_a = "\n".join(pre_a[0].template + post_a[0].template)
    script_b = "\n".join(pre_b[0].template + post_b[0].template)

    assert 'mod_a__monitor_log="' in script_a
    assert "mod_a__monitor_pid=$!" in script_a
    assert "_ramble_stop_mod_a__monitor() {" in script_a
    assert "\n_ramble_stop_mod_a__monitor" in script_a

    assert 'mod_b__monitor_log="' in script_b
    assert "mod_b__monitor_pid=$!" in script_b
    assert "_ramble_stop_mod_b__monitor() {" in script_b
    assert "\n_ramble_stop_mod_b__monitor" in script_b

    mod_digit = mod_cls("/not/a/path")
    mod_digit.name = "1st-mod"
    mod_digit.expander = ramble.expander.Expander({}, None)
    pre_d, post_d = mod_digit.build_executable_monitor("sleep", "watcher", "echo d")
    script_d = "\n".join(pre_d[0].template + post_d[0].template)

    assert 'monitor_1st_mod__watcher_log="' in script_d
    assert "monitor_1st_mod__watcher_pid=$!" in script_d
    assert "_ramble_stop_monitor_1st_mod__watcher() {" in script_d
    assert "\n_ramble_stop_monitor_1st_mod__watcher" in script_d
