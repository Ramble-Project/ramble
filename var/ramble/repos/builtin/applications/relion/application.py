# Copyright 2022-2026 The Ramble Authors
#
# Licensed under the Apache License, Version 2.0 <LICENSE-APACHE or
# https://www.apache.org/licenses/LICENSE-2.0> or the MIT license
# <LICENSE-MIT or https://opensource.org/licenses/MIT>, at your
# option. This file may not be copied, modified, or distributed
# except according to those terms.

import glob
import os
import re

from ramble.appkit import *
from ramble.expander import Expander


class Relion(ExecutableApplication):
    """RELION (for REgularised LIkelihood OptimisatioN) is a stand-alone
    computer program that employs an empirical Bayesian approach to refinement
    of (multiple) 3D reconstructions or 2D class averages in electron
    cryo-microscopy (cryo-EM).

    https://relion.readthedocs.io/en/release-5.0/index.html
    """

    name = "relion"

    maintainers("tteggelit")

    tags("cryo-em", "bioinformatics", "hpc-benchmark")

    version("5.0.1", description="Version 5.0.1 of RELION", preferred=True)
    version("4.0.1", description="Version 4.0.1 of RELION")
    version("4.0.0", description="Version 4.0.0 of RELION")
    version("3.1.4", description="Version 3.1.4 of RELION")
    version("3.1.3", description="Version 3.1.3 of RELION")
    version("3.1.2", description="Version 3.1.2 of RELION")
    version("3.1.1", description="Version 3.1.1 of RELION")
    version("3.1.0", description="Version 3.1.0 of RELION")
    version("3.0.8", description="Version 3.0.8 of RELION")
    version("3.0.7", description="Version 3.0.7 of RELION")

    variant(
        "cuda",
        default=False,
        values=[True, False],
        description="CUDA GPU acceleration support variant",
    )

    variant(
        "nvhpc",
        default=False,
        values=[True, False],
        description="Use NVIDIA HPC SDK compiler (%nvhpc) and bundled GPU-aware MPI (nvhpc +mpi)",
    )

    with when("+nvhpc"):
        conflict(
            "~cuda",
            msg="The nvhpc variant requires cuda to be enabled (+cuda)",
        )

    variant(
        "altcpu",
        default=False,
        values=[True, False],
        description="Use vectorized CPU acceleration (SIMD/TBB)",
    )

    with when("+altcpu"):
        conflict(
            "+cuda",
            msg="The altcpu variant cannot be enabled with cuda (+cuda)",
        )

    variant(
        "mklfft",
        default=False,
        values=[True, False],
        description="Use Intel MKL rather than FFTW for FFT",
    )

    variant(
        "double",
        default=True,
        values=[True, False],
        description="Double precision CPU code",
    )

    variant(
        "double-gpu",
        default=False,
        values=[True, False],
        description="Double precision GPU code",
    )

    with when("package_manager_family=spack"):
        define_compiler("gcc14", pkg_spec="gcc@14.2.0")

        define_compiler(
            "nvhpc",
            pkg_spec="nvhpc +mpi",
            compiler_spec="nvhpc",
            when=["+nvhpc"],
        )

        software_spec(
            "intel-mpi",
            pkg_spec="intel-oneapi-mpi@2021.17.2",
            when=["~nvhpc"],
        )

        software_spec(
            "nvhpc-mpi",
            pkg_spec="nvhpc +mpi",
            when=["+nvhpc"],
        )

        # `ctffind` (a transitive runtime dependency of `relion`) depends on
        # `wxwidgets`, whose default `+gui` pulls in `gtkplus`/X11. Keeping
        # `wxwidgets ~gui` as a separate `software_spec` compiled with `gcc14`
        # (rather than inlining `^wxwidgets ~gui` into `relion`'s `pkg_spec`)
        # avoids pulling in GUI libraries while letting `spack-lightweight`
        # safely append `%{compiler}` to the end of each `pkg_spec`.
        software_spec(
            "wxwidgets",
            pkg_spec="wxwidgets ~gui",
            compiler="gcc14",
        )

        _relion_ver = "{application::relion::version}"

        # Note: In Spack, building `relion +cuda` raises ValueError unless
        # `cuda_arch` is explicitly set (e.g., `cuda_arch=80` / `90`).
        for comp_when, comp_name, comp_suffix in (
            ("~nvhpc", "gcc14", ""),
            ("+nvhpc", "nvhpc", "-nvhpc"),
        ):
            with when(comp_when), when("~altcpu"):
                with default_args(compiler=comp_name):
                    software_spec(
                        f"relion-{_relion_ver}{comp_suffix}",
                        pkg_spec="relion@{application::relion::version} "
                        + "~gui ~ghostscript "
                        + "{application::variant::cuda} "
                        + "{application::variant::double} "
                        + "{application::variant::double-gpu} "
                        + "{application::variant::mklfft}",
                        when=["application_version@4.0.0:"],
                    )

                    software_spec(
                        f"relion3-{_relion_ver}{comp_suffix}",
                        pkg_spec="relion@{application::relion::version} "
                        + "~gui "
                        + "{application::variant::cuda} "
                        + "{application::variant::double} "
                        + "{application::variant::double-gpu} "
                        + "{application::variant::mklfft}",
                        when=["application_version@:3.1.4"],
                    )

        with when("~nvhpc"), when("+altcpu"):
            with default_args(compiler="gcc14"):
                software_spec(
                    f"relion-{_relion_ver}-altcpu",
                    pkg_spec="relion@{application::relion::version} "
                    + "~gui ~ghostscript "
                    + "{application::variant::cuda} "
                    + "{application::variant::altcpu} "
                    + "{application::variant::double} "
                    + "{application::variant::double-gpu} "
                    + "{application::variant::mklfft}",
                    when=["application_version@4.0.0:"],
                )

                software_spec(
                    f"relion3-{_relion_ver}-altcpu",
                    pkg_spec="relion@{application::relion::version} "
                    + "~gui "
                    + "{application::variant::cuda} "
                    + "{application::variant::altcpu} "
                    + "{application::variant::double} "
                    + "{application::variant::double-gpu} "
                    + "{application::variant::mklfft}",
                    when=["application_version@:3.1.4"],
                )

        required_package("relion")

    input_file(
        "plasmodium_ribosome",
        url="ftp://ftp.mrc-lmb.cam.ac.uk/pub/scheres/relion_benchmark.tar.gz",
        sha256="c7d34a1c98ba956aa0a9b4534921c285c07bab4b9bd8ac3ee1604353c6cccd11",
        description="Plasmodium falciparum 80S ribosome standard RELION benchmark dataset (EMD-2660, 105,247 particles)",
    )

    executable(
        "print-version",
        template="{relion_version_bin} --version",
        use_mpi=False,
        output_capture=OUTPUT_CAPTURE.ALL,
    )

    executable(
        "stage-links",
        template=[
            "ln -sfn {input_path}/Particles {experiment_run_dir}/Particles",
            "ln -sfn {input_path}/emd_2660.map {experiment_run_dir}/emd_2660.map",
        ],
        use_mpi=False,
    )

    executable(
        "execute-class2d",
        template="{relion_bin} "
        + "--i {star_file} "
        + "--o {output_prefix} "
        + "--ctf "
        + "--iter {n_iter} "
        + "--tau2_fudge 2 "
        + "--particle_diameter 360 "
        + "--K {num_classes} "
        + "--flatten_solvent "
        + "--zero_mask "
        + "--oversampling 1 "
        + "--psi_step 6 "
        + "--offset_range 5 "
        + "--offset_step 2 "
        + "--norm "
        + "--scale "
        + "--random_seed 0 "
        + "--j {n_threads} "
        + "--pool {pool} "
        + "--pad 2 "
        + "{dont_combine_weights_via_disc} "
        + "{preread_flags} "
        + "{scratch_flags} "
        + "{accel_flags} "
        + "{additional_args}",
        use_mpi=True,
        output_capture=OUTPUT_CAPTURE.ALL,
    )

    executable(
        "execute-class3d",
        template="{relion_bin} "
        + "--i {star_file} "
        + "--o {output_prefix} "
        + "--ref {ref_map} "
        + "--firstiter_cc "
        + "--ini_high 60 "
        + "--ctf "
        + "--iter {n_iter} "
        + "--tau2_fudge 4 "
        + "--particle_diameter 360 "
        + "--K {num_classes} "
        + "--flatten_solvent "
        + "--zero_mask "
        + "--oversampling 1 "
        + "--healpix_order 2 "
        + "--offset_range 5 "
        + "--offset_step 2 "
        + "--sym C1 "
        + "--norm "
        + "--scale "
        + "--random_seed 0 "
        + "--j {n_threads} "
        + "--pool {pool} "
        + "--pad 2 "
        + "{dont_combine_weights_via_disc} "
        + "{preread_flags} "
        + "{scratch_flags} "
        + "{accel_flags} "
        + "{additional_args}",
        use_mpi=True,
        output_capture=OUTPUT_CAPTURE.ALL,
    )

    executable(
        "execute-refine3d",
        template="{relion_bin} "
        + "--auto_refine "
        + "--split_random_halves "
        + "--i {star_file} "
        + "--o {output_prefix} "
        + "--ref {ref_map} "
        + "--firstiter_cc "
        + "--ini_high 60 "
        + "--ctf "
        + "--particle_diameter 360 "
        + "--flatten_solvent "
        + "--zero_mask "
        + "--oversampling 1 "
        + "--healpix_order 2 "
        + "--auto_local_healpix_order 4 "
        + "--offset_range 5 "
        + "--offset_step 2 "
        + "--sym C1 "
        + "--low_resol_join_halves 40 "
        + "--norm "
        + "--scale "
        + "--random_seed 0 "
        + "--j {n_threads} "
        + "--pool {pool} "
        + "--pad 2 "
        + "{dont_combine_weights_via_disc} "
        + "{preread_flags} "
        + "{scratch_flags} "
        + "{accel_flags} "
        + "{additional_args}",
        use_mpi=True,
        output_capture=OUTPUT_CAPTURE.ALL,
    )

    workload(
        "class2d",
        executables=["print-version", "stage-links", "execute-class2d"],
        input="plasmodium_ribosome",
    )

    workload(
        "class3d",
        executables=["print-version", "stage-links", "execute-class3d"],
        input="plasmodium_ribosome",
    )

    workload(
        "refine3d",
        executables=["print-version", "stage-links", "execute-refine3d"],
        input="plasmodium_ribosome",
    )

    workload_group(
        "all_workloads",
        workloads=[
            "class2d",
            "class3d",
            "refine3d",
        ],
    )

    workload_group(
        "classification_workloads",
        workloads=[
            "class2d",
            "class3d",
        ],
    )

    workload_group(
        "3d_workloads",
        workloads=[
            "class3d",
            "refine3d",
        ],
    )

    workload_variable(
        "relion_bin",
        default="relion_refine_mpi",
        description="RELION refinement executable name",
        workload_group="all_workloads",
    )

    workload_variable(
        "relion_version_bin",
        default="relion_refine",
        description="Serial RELION binary used to query version info without invoking MPI",
        workload_group="all_workloads",
    )

    workload_variable(
        "input_path",
        default="{plasmodium_ribosome}",
        description="Path to the unpacked RELION benchmark dataset",
        workload_group="all_workloads",
    )

    workload_variable(
        "star_file",
        default="Particles/shiny_2sets.star",
        description="Input particle STAR file relative to experiment_run_dir",
        workload_group="all_workloads",
    )

    workload_variable(
        "output_prefix",
        default="./run",
        description="Output filename prefix for RELION run files",
        workload_group="all_workloads",
    )

    workload_variable(
        "pool",
        default="100",
        description="Number of particles pooled together per batch for CPU/GPU processing",
        workload_group="all_workloads",
    )

    workload_variable(
        "dont_combine_weights_via_disc",
        default="--dont_combine_weights_via_disc",
        values=["--dont_combine_weights_via_disc", ""],
        description="Send large arrays of summed weights via MPI instead of writing to disk",
        workload_group="all_workloads",
    )

    workload_variable(
        "preread_flags",
        default="",
        values=["", "--preread_images"],
        description="Pre-read all particle images into RAM on the MPI leader rank",
        workload_group="all_workloads",
    )

    workload_variable(
        "scratch_flags",
        default="",
        description="Optional --scratch_dir <path> flag to copy particles to fast local scratch",
        workload_group="all_workloads",
    )

    workload_variable(
        "accel_flags",
        default="",
        description="Hardware acceleration flags (--gpu for CUDA, --cpu for altcpu SIMD)",
        workload_group="all_workloads",
    )

    with when("+cuda"):
        workload_variable(
            "gpu_ids",
            default="",
            description="GPU device ID mapping (e.g., '0:1:2:3') or empty string for automatic assignment",
            workload_group="all_workloads",
        )

        workload_variable(
            "accel_flags",
            default='--gpu "{gpu_ids}"',
            description="Enable GPU offloading for RELION refinement",
            workload_group="all_workloads",
        )

    with when("+altcpu"):
        workload_variable(
            "accel_flags",
            default="--cpu",
            description="Enable vectorized CPU acceleration (--cpu) for RELION refinement",
            workload_group="all_workloads",
        )

    workload_variable(
        "additional_args",
        default="",
        description="Additional command-line arguments passed to relion_refine_mpi",
        workload_group="all_workloads",
    )

    workload_variable(
        "n_iter",
        default="25",
        description="Number of expectation-maximization iterations",
        workload_group="classification_workloads",
    )

    workload_variable(
        "num_classes",
        workload_defaults={
            "class2d": "200",
            "class3d": "6",
        },
        description="Number of classes (K)",
    )

    workload_variable(
        "ref_map",
        default="emd_2660.map:mrc",
        description="Initial 3D reference map",
        workload_group="3d_workloads",
    )

    # Matches: "RELION version: 5.0.1 (debug-build)"
    figure_of_merit(
        "RELION version",
        fom_regex=r"RELION version:\s*(?P<version>\S+)",
        group_name="version",
        units="",
        fom_type=FomType.INFO,
    )

    # Matches: "Precision: BASE=double, VECTOR-ACC=single"
    figure_of_merit(
        "Precision",
        fom_regex=r"Precision:\s*(?P<precision>.*)",
        group_name="precision",
        units="",
        fom_type=FomType.INFO,
    )

    stats_file_str = os.path.join(
        Expander.expansion_str("experiment_run_dir"), "relion_stats.out"
    )

    # Matches (in relion_stats.out):
    #   "Iteration 1: e_step_time = 1353.0000 s, wall_time = 1670.2612 s"
    iter_fom_regex = (
        r"Iteration\s+(?P<iter>[0-9]+):\s+"
        + r"e_step_time\s*=\s*(?P<e_step_time>[0-9]+\.[0-9]+)\s*s"
        + r"(?:,\s*wall_time\s*=\s*(?P<iter_wall_time>[0-9]+\.[0-9]+)\s*s)?"
    )

    figure_of_merit_context(
        "Expectation iteration",
        regex=iter_fom_regex,
        output_format="Iteration {iter}",
    )

    figure_of_merit(
        "Iteration E-step time",
        log_file=stats_file_str,
        fom_regex=iter_fom_regex,
        group_name="e_step_time",
        units="s",
        fom_type=FomType.TIME,
        contexts=["Expectation iteration"],
    )

    figure_of_merit(
        "Iteration wall time",
        log_file=stats_file_str,
        fom_regex=iter_fom_regex,
        group_name="iter_wall_time",
        units="s",
        fom_type=FomType.TIME,
        contexts=["Expectation iteration"],
    )

    # Matches (in relion_stats.out): "Completed iterations: 5"
    figure_of_merit(
        "Completed iterations",
        log_file=stats_file_str,
        fom_regex=r"Completed iterations:\s+(?P<completed_iters>[0-9]+)",
        group_name="completed_iters",
        units="",
        fom_type=FomType.MEASURE,
    )

    # Matches (in relion_stats.out): "Total E-step time: 5125.8000 s"
    figure_of_merit(
        "Total E-step time",
        log_file=stats_file_str,
        fom_regex=r"Total E-step time:\s+(?P<total_e_time>[0-9]+\.[0-9]+)\s+s",
        group_name="total_e_time",
        units="s",
        fom_type=FomType.TIME,
    )

    # Matches (in relion_stats.out): "Total iteration wall time: 6226.8765 s"
    figure_of_merit(
        "Total iteration wall time",
        log_file=stats_file_str,
        fom_regex=r"Total iteration wall time:\s+(?P<total_wall_time>[0-9]+\.[0-9]+)\s+s",
        group_name="total_wall_time",
        units="s",
        fom_type=FomType.TIME,
    )

    # Matches (in relion_stats.out): "Final resolution: 7.537472 Angstroms"
    figure_of_merit(
        "Final resolution",
        log_file=stats_file_str,
        fom_regex=r"Final resolution:\s+(?P<final_res>[0-9]+(?:\.[0-9]+)?)\s+Angstroms",
        group_name="final_res",
        units="Angstroms",
        fom_type=FomType.MEASURE,
    )

    # relion_refine_mpi requires >= 2 ranks (1 leader + >= 1 worker) for
    # class2d/class3d, and >= 3 (odd) ranks for refine3d (--split_random_halves
    # keeps 1 leader plus an equal split across two half-sets).
    with when("workload_group=classification_workloads"):
        register_validator(
            name="min_mpi_ranks",
            predicate="{n_ranks} >= 2",
            message=(
                "RELION {workload_name} uses relion_refine_mpi which requires "
                "at least 2 MPI ranks (1 leader + >= 1 worker), got "
                "n_ranks = {n_ranks}"
            ),
            fail_on_invalid=True,
        )

        success_criteria(
            "Completed Iterations",
            mode="fom_comparison",
            fom_name="Completed iterations",
            formula="int({value}) == int({n_iter})",
        )

    with when("workload_name=refine3d"):
        register_validator(
            name="refine3d_mpi_ranks",
            predicate="{n_ranks} >= 3 and {n_ranks} % 2 == 1",
            message=(
                "RELION refine3d with --split_random_halves requires an odd "
                "number of MPI ranks >= 3 (1 leader + equal split across two "
                "halves), got n_ranks = {n_ranks}"
            ),
            fail_on_invalid=True,
        )

        success_criteria(
            "Completed Iterations",
            mode="fom_comparison",
            fom_name="Completed iterations",
            formula="int({value}) > 0",
        )

    success_criteria(
        "Final Resolution Produced",
        mode="fom_comparison",
        fom_name="Final resolution",
        formula="float({value}) > 0",
    )

    # Rejects fatal error banners such as:
    #   "in: /path/to/src/file.cpp, line 123\nERROR: ..." or "=== RELION_ERROR ==="
    # Note: Ramble's string success_criteria uses re.match() (anchored at start
    # of line), so `.*` is required before RELION_ERROR.
    success_criteria(
        "No RELION Fatal Error",
        mode="string",
        anti_match=r"(?:.*RELION_ERROR|^ERROR:)",
    )

    archive_pattern("{experiment_run_dir}/{output_prefix}_it*_optimiser.star")
    archive_pattern(
        "{experiment_run_dir}/{output_prefix}_optimiser.star",
        when=["workload_name=refine3d"],
    )
    archive_pattern("{experiment_run_dir}/{output_prefix}*_model.star")

    def _prepare_analysis(self, workspace, app_inst=None):
        """Parse RELION iteration timings from log output and checkpoint files."""
        exp_dir = self.expander.expand_var_name("experiment_run_dir")
        log_path = self.expander.expand_var_name("log_file")
        output_prefix = self.expander.expand_var_name("output_prefix")

        # Matches:
        #   " Expectation iteration 1 of 25" (class2d / class3d)
        #   " Expectation iteration 1"       (refine3d)
        iter_header_re = re.compile(
            r"^\s*Expectation iteration\s+(?P<iter>[0-9]+)"
        )
        # Matches the completed progress bar line at the end of an E-step:
        #   "22.63/22.55 min ............................................................~~(,_,"> yum!"
        #   "  40/  40 sec ............................................................~~(,_,"> yum!"
        progress_done_re = re.compile(
            r"^\s*(?P<elapsed>[0-9]+(?:\.[0-9]+)?)/\s*(?P<total>[0-9]+(?:\.[0-9]+)?)\s+"
            + r"(?P<unit>sec|min|hrs)\s+\.+~~\(,_,\">\s+yum!"
        )
        # Matches (in *_model.star):
        #   "_rlnCurrentResolution                       7.537472"
        star_res_re = re.compile(
            r"^\s*_rlnCurrentResolution\s+(?P<res>[0-9]+(?:\.[0-9]+)?)"
        )
        unit_scale = {"sec": 1.0, "min": 60.0, "hrs": 3600.0}

        e_step_times = {}
        if os.path.isfile(log_path):
            current_iter = None
            with open(log_path, encoding="utf-8") as f:
                for line in f:
                    m_iter = iter_header_re.match(line)
                    if m_iter:
                        current_iter = int(m_iter.group("iter"))
                        continue

                    if current_iter is not None:
                        m_prog = progress_done_re.match(line)
                        if m_prog:
                            val = float(m_prog.group("elapsed"))
                            unit = m_prog.group("unit")
                            e_step_times[current_iter] = val * unit_scale[unit]
                            current_iter = None

        # Compute full iteration wall times from checkpoint *_itNNN_optimiser.star
        # mtimes if available. Caveat: Ramble's `archive` uses `shutil.copy`,
        # which does not preserve file mtimes; re-analyzing archived checkpoints
        # therefore yields zero/near-zero deltas and loses true wall times.
        iter_mtimes = {}
        star_pattern = os.path.join(
            exp_dir, f"{output_prefix}_it*_optimiser.star"
        )
        prefix_base = os.path.basename(output_prefix)
        # Matches checkpoint filenames such as: "run_it005_optimiser.star"
        star_iter_re = re.compile(
            rf"{re.escape(prefix_base)}_it(?P<iter>[0-9]+)_optimiser\.star$"
        )
        for path in glob.glob(star_pattern):
            m_star = star_iter_re.search(os.path.basename(path))
            if m_star and os.path.isfile(path):
                iter_mtimes[int(m_star.group("iter"))] = os.path.getmtime(path)

        workload_name = self.expander.expand_var_name("workload_name")
        if workload_name == "refine3d" and iter_mtimes and e_step_times:
            # On convergence, refine3d writes `{output_prefix}_optimiser.star`
            # (RELION 3.2+) and `{output_prefix}_model.star` instead of
            # `{output_prefix}_itNNN_optimiser.star` for the final iteration
            # (including the gold-standard full maximization).
            next_iter = max(iter_mtimes.keys()) + 1
            if next_iter == max(e_step_times.keys()):
                for fname in (
                    f"{output_prefix}_optimiser.star",
                    f"{output_prefix}_model.star",
                ):
                    final_star = os.path.join(exp_dir, fname)
                    if os.path.isfile(final_star):
                        iter_mtimes[next_iter] = os.path.getmtime(final_star)
                        break

        iter_wall_times = {}
        for it in sorted(iter_mtimes.keys()):
            if it > 0 and (it - 1) in iter_mtimes:
                dt = iter_mtimes[it] - iter_mtimes[it - 1]
                # Guard against identical timestamps (e.g., copied/archived files)
                if dt > 0.0:
                    iter_wall_times[it] = dt

        # Extract _rlnCurrentResolution from final model.star
        final_res = None
        if workload_name == "refine3d":
            model_file = f"{output_prefix}_model.star"
        else:
            n_iter_str = self.expander.expand_var_name("n_iter")
            if n_iter_str.isdigit():
                model_file = (
                    f"{output_prefix}_it{int(n_iter_str):03d}_model.star"
                )
            else:
                model_file = f"{output_prefix}_model.star"
        model_path = os.path.join(exp_dir, model_file)
        if os.path.isfile(model_path):
            with open(model_path, encoding="utf-8") as mf:
                for line in mf:
                    m_sr = star_res_re.match(line)
                    if m_sr:
                        final_res = m_sr.group("res")
                        break

        stats_path = os.path.join(exp_dir, "relion_stats.out")
        all_iters = sorted(
            set(e_step_times.keys()) | set(iter_wall_times.keys())
        )
        if all_iters and os.path.isdir(exp_dir):
            with open(stats_path, "w+", encoding="utf-8") as f:
                for it in all_iters:
                    e_val = e_step_times.get(it, 0.0)
                    if it in iter_wall_times:
                        f.write(
                            f"Iteration {it}: e_step_time = {e_val:.4f} s, "
                            f"wall_time = {iter_wall_times[it]:.4f} s\n"
                        )
                    else:
                        f.write(
                            f"Iteration {it}: e_step_time = {e_val:.4f} s\n"
                        )

                f.write(f"Completed iterations: {len(all_iters)}\n")

                if e_step_times:
                    total_e = sum(e_step_times.values())
                    f.write(f"Total E-step time: {total_e:.4f} s\n")

                if iter_wall_times:
                    total_w = sum(iter_wall_times.values())
                    f.write(f"Total iteration wall time: {total_w:.4f} s\n")

                if final_res is not None:
                    f.write(f"Final resolution: {final_res} Angstroms\n")
        elif os.path.isfile(stats_path):
            os.remove(stats_path)
