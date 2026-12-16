# Copyright 2022-2026 The Ramble Authors
#
# Licensed under the Apache License, Version 2.0 <LICENSE-APACHE or
# https://www.apache.org/licenses/LICENSE-2.0> or the MIT license
# <LICENSE-MIT or https://opensource.org/licenses/MIT>, at your
# option. This file may not be copied, modified, or distributed
# except according to those terms.

from ramble.appkit import *


class StageFiles(ExecutableApplication):
    name = "stage-files"

    stage_files(
        name="stage-dir-overlay",
        src="{src_dir}",
        dst="{experiment_run_dir}/staged_overlay",
        method="cp",
    )
    stage_files(
        name="stage-dir-replace",
        src="{src_dir}",
        dst="{experiment_run_dir}/staged_replace",
        method="cp",
        replace=True,
    )
    stage_files(
        name="stage-glob",
        src="{glob_dir}/*",
        dst="{experiment_run_dir}",
        method="cp",
        into_dir=True,
    )
    stage_files(
        name="stage-single-glob",
        src="{single_glob_dir}/conf.*",
        dst="{experiment_run_dir}/conf",
        method="cp",
    )
    stage_files(
        name="stage-link",
        src="{link_src}",
        dst="{experiment_run_dir}/linked_dir",
        method="symbolic_link",
    )
    executable(
        "execute",
        template="touch {experiment_run_dir}/staged_replace/run_artifact.txt",
    )

    workload(
        "test",
        executables=[
            "stage-dir-overlay",
            "stage-dir-replace",
            "stage-glob",
            "stage-single-glob",
            "stage-link",
            "execute",
        ],
    )

    workload_variable(
        "src_dir", default="", description="Directory to copy", workload="test"
    )
    workload_variable(
        "glob_dir", default="", description="Glob source dir", workload="test"
    )
    workload_variable(
        "single_glob_dir",
        default="",
        description="Single-file glob dir",
        workload="test",
    )
    workload_variable(
        "link_src",
        default="",
        description="Directory to symlink",
        workload="test",
    )
