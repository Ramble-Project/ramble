# Copyright 2022-2026 The Ramble Authors
#
# Licensed under the Apache License, Version 2.0 <LICENSE-APACHE or
# https://www.apache.org/licenses/LICENSE-2.0> or the MIT license
# <LICENSE-MIT or https://opensource.org/licenses/MIT>, at your
# option. This file may not be copied, modified, or distributed
# except according to those terms.

import os

import ramble.paths

HELPER_SCRIPT_NAME = "_ramble_stager.py"

STAGING_METHODS = ("cp", "rsync", "symbolic_link", "hard_link", "install")


def get_stager_source_path():
    """Returns the source path to the stager script in Ramble's share directory"""
    return os.path.join(ramble.paths.share_path, "scripts", HELPER_SCRIPT_NAME)


def get_stager_exec_path():
    """Returns the path to the stager script to use in a workspace"""
    return f"{{workspace_shared}}/utilities/{HELPER_SCRIPT_NAME}"


def get_stager_script():
    """Returns the content of the standalone stager script"""
    with open(get_stager_source_path(), encoding="utf-8") as f:
        return f.read()


def resolve_into_dir(dst, into_dir=None):
    """Return True when staging should place sources inside directory ``dst``."""
    if dst is None:
        if into_dir is False:
            raise ValueError("into_dir=False requires an explicit dst.")
        return True

    inferred = dst in (".", "..", "./", "{experiment_run_dir}") or dst.endswith(("/", "/.", "/.."))
    if into_dir is None:
        return inferred
    if into_dir is False and inferred:
        raise ValueError(f"into_dir=False conflicts with directory-style destination '{dst}'.")
    return bool(into_dir)


def build_stage_command(src, dst, method, into_dir=None, replace=False):
    """Build the shell command invoking the stager helper for a single pair."""
    use_into_dir = resolve_into_dir(dst, into_dir=into_dir)
    if use_into_dir and replace:
        raise ValueError("replace=True cannot be used when staging into an enclosing directory.")

    target_dst = "{experiment_run_dir}/." if dst is None else dst
    script_path = get_stager_exec_path()
    parts = [
        f'python3 "{script_path}"',
        f"--method {method}",
        f'--dst "{target_dst}"',
        '--run-dir "{experiment_run_dir}"',
    ]
    if use_into_dir:
        parts.append("--into-dir")
    elif into_dir is False:
        parts.append("--no-into-dir")
    if replace:
        parts.append("--replace")
    parts.append(f"-- {src}")
    return " ".join(parts)
