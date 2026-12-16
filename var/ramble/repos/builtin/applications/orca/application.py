# Copyright 2022-2026 The Ramble Authors
#
# Licensed under the Apache License, Version 2.0 <LICENSE-APACHE or
# https://www.apache.org/licenses/LICENSE-2.0> or the MIT license
# <LICENSE-MIT or https://opensource.org/licenses/MIT>, at your
# option. This file may not be copied, modified, or distributed
# except according to those terms.

import os

from ramble.appkit import *


class Orca(ExecutableApplication):
    """Define the ORCA application.

    For more details, see https://www.faccts.de/orca/.
    """

    name = "orca"

    tags("quantum-chemistry", "electronic-structure")

    version("5.0.4", "Version 5.0.4 of ORCA", preferred=True)

    with when("package_manager_family=spack"):
        software_spec(
            "orca-{application::orca::version}",
            pkg_spec="orca@{application::orca::version}",
        )
        software_spec("openmpi412", pkg_spec="openmpi@4.1.2")

    input_file(
        "orca_in",
        # Assumes the presence of an example_deck in cwd
        url=f"file://{os.path.join(os.getcwd(), 'example_deck.tar.gz')}",
        description="Input deck archive for ORCA",
    )

    cleanup(
        name="clear_prior_checkpoints",
        regex=r".*_Compound_.*|.*\.txt$",
        directory="{scratch_dir}",
        pre=True,
    )

    stage_files(
        name="stage-input",
        src=os.path.join("{input_path}", "*"),
        dst="{scratch_dir}",
        into_dir=True,
    )

    # The only way to configure total ranks launched is by changing the PAL nprocs keyword
    # in the main input file.
    scratch_in_path = os.path.join("{scratch_dir}", "{main_input_file}")
    edit_file(
        "configure_nprocs",
        file_path=scratch_in_path,
        match=r"nprocs.*",
        replace="nprocs {n_ranks}",
    )

    # orca requires the full path when running in parallel
    orca_exec_path = os.path.join("{orca_path}", "bin", "orca")
    executable(
        "run_orca",
        f'{orca_exec_path} {scratch_in_path} "{{ompi_args}}"',
        use_mpi=False,
    )

    workload(
        "standard",
        executables=[
            "stage-input",
            "configure_nprocs",
            "run_orca",
        ],
        input="orca_in",
    )
    workload_variable(
        "scratch_dir",
        default="{experiment_run_dir}",
        description="Scratch directory",
        workload="standard",
    )
    workload_variable(
        "input_path",
        default="{orca_in}",
        description="Path for the fetched input deck",
        workload="standard",
    )
    workload_variable(
        "main_input_file",
        default="inputfile.inp",
        description="Leaf name of the main input file",
        workload="standard",
    )
    workload_variable(
        "ompi_args",
        default="",
        description="Extra openmpi args supplied to orca",
        workload="standard",
    )

    figure_of_merit(
        "Total run time",
        fom_regex=r"^\s*TOTAL RUN TIME:\s*(?P<time_str>.*)",
        group_name="time_str",
        units="",
    )

    success_criteria(
        "Error free",
        mode="string",
        anti_match=r".*?Error:",
    )
    success_criteria(
        "Normal termination",
        mode="string",
        match=r".*?ORCA TERMINATED NORMALLY",
    )
