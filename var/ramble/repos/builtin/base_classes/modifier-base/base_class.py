# Copyright 2022-2026 The Ramble Authors
#
# Licensed under the Apache License, Version 2.0 <LICENSE-APACHE or
# https://www.apache.org/licenses/LICENSE-2.0> or the MIT license
# <LICENSE-MIT or https://opensource.org/licenses/MIT>, at your
# option. This file may not be copied, modified, or distributed
# except according to those terms.
"""Define base classes for modifier definitions"""

import fnmatch
import re

import ramble.config
import ramble.repository
import ramble.util.shell_utils
from ramble.error import (
    ConflictingModifiersError,
    InvalidModeError,
    ModifierError,
)
from ramble.language.language_base import DirectiveMeta
from ramble.language.modifier_language import (
    mode,
    modifier_conflict,
)
from ramble.pipeline import pipelines as pipeline_enum
from ramble.util.conflicts import MODIFIER_CONFLICT
from ramble.util.executable import CommandExecutable
from ramble.util.logger import logger
from ramble.util.naming import NS_SEPARATOR

ObjectMixin = ramble.repository.get_base_class("object-mixin")


class ModifierBase(ObjectMixin, metaclass=DirectiveMeta):
    name = "modifier-base"
    origin_type = "modifier"
    _builtin_name = NS_SEPARATOR.join(
        ("modifier_builtin", "{obj_name}", "{name}")
    )
    _mod_prefix_builtin = f"modifier_builtin{NS_SEPARATOR}"
    _language_types = ["modifier", "shared"]
    pipelines = [
        pipeline_enum.analyze,
        pipeline_enum.archive,
        pipeline_enum.mirror,
        pipeline_enum.setup,
        pipeline_enum.pushtocache,
        pipeline_enum.execute,
        pipeline_enum.logs,
    ]

    modifier_conflict(MODIFIER_CONFLICT.name_executables)
    mode("disabled", description="Mode to disable all modifier functionality")

    def __init__(self, file_path):
        super().__init__(file_path)

        self._on_executables = ["*"]
        self.expander = None
        self._usage_mode = None
        self._executable_modification_applied = set()

        self._mod_regex = re.compile(
            self._mod_prefix_builtin + f"{self.name}{NS_SEPARATOR}"
        )

    def copy(self):
        """Deep copy a modifier instance"""
        new_copy = super().copy()
        new_copy._on_executables = self._on_executables.copy()
        new_copy._usage_mode = self._usage_mode

        return new_copy

    def satisfy_when(self, when_key):
        return self.expander.satisfies(when_key, self.experiment_variants())

    def set_usage_mode(self, mode):
        """Set the usage mode for this modifier.

        If not set, or given an empty string the modifier tries to auto-detect a mode.

        If it cannot auto detect the usage mode, an error is raised.
        """
        if mode:
            self._usage_mode = mode
        elif getattr(self, "default_usage_mode", None) is not None:
            self._usage_mode = self.default_usage_mode
            if len(logger.log_stack) >= 1:
                logger.msg(
                    f"    Using default usage mode {self._usage_mode} on modifier {self.name}"
                )
        else:
            non_disabled_modes = set(self.modes)
            non_disabled_modes.remove("disabled")
            if len(non_disabled_modes) != 1:
                raise InvalidModeError(
                    "Cannot auto determine usage "
                    f"mode for modifier {self.name}"
                )

            self._usage_mode = non_disabled_modes.pop()
            if len(logger.log_stack) >= 1:
                logger.msg(
                    f"    Using default usage mode {self._usage_mode} on modifier {self.name}"
                )

        if self._usage_mode == "disabled":
            self.disabled = True

    def set_modifier_variants(self):
        """Set the variants for this modifier.

        Requires usage mode to be set first."""
        self.object_variants.multi_value_variant(
            "modifier",
            value=self.name,
        )

        self.object_variants.multi_value_variant(
            f"{self.name}_mode",
            value=self._usage_mode,
        )

    def set_on_executables(self, on_executables):
        """Set the executables this modifier applies to.

        If given an empty list or a value of None, the default of: '*' is usage.
        """
        if on_executables:
            if not isinstance(on_executables, list):
                raise ModifierError(
                    f"Modifier {self.name} given an unsupported on_executables "
                    f"type of {type(on_executables)}"
                )

            self._on_executables = list(on_executables)
        else:
            self._on_executables = ["*"]

    def inherit_from_application(self, app):
        self.app_inst = app
        self.expander = app.expander.copy()

        for name, value in app.variants.items():
            expanded_value = self.expander.expand_var(value, typed=True)
            self.object_variants.experiment_variant(name, expanded_value)

        modded_vars = self.modded_variables(app)
        self.expander._variables.update(modded_vars)

    @property
    def conflict_value(self):
        """
        Evaluate when sets to determine the most restrictive conflict that is currently satisfied.
        """
        value = None
        for when_set, conflict_value in self.modifier_conflicts.items():
            if self.expander.satisfies(when_set, self.object_variants):
                if value is None or conflict_value.value < value.value:
                    value = conflict_value
        return value

    def check_conflicts(self, existing_modifiers):
        """Evaluate conflicts with other existing modifiers.


        Iterate over (input) existing modifiers, and evaluate if they conflict based on
        this modifier's conflict setting.

        Args:
            existing_modifiers: Existing modifiers in a list
        """
        conflict_value = self.conflict_value

        if conflict_value is None:
            return

        self_idx = len(existing_modifiers)
        on_executables = set(self._on_executables)

        def _raise_conflict(mod_inst, mod_idx, reason, **cfg_kwargs):
            comp_str = mod_inst.config_str(
                index=mod_idx, indent=4, **cfg_kwargs
            )
            self_str = self.config_str(index=self_idx, indent=4, **cfg_kwargs)
            raise ConflictingModifiersError(
                f"Two modifier definitions conflict by having the same {reason}.\n"
                f"Modifier 1:\n{comp_str}"
                f"Modifier 2:\n{self_str}"
            )

        for mod_idx, mod_inst in enumerate(existing_modifiers):
            if mod_inst is self:
                self_idx = mod_idx
                continue

            # Don't check conflicts if they are different modifiers
            if mod_inst.name != self.name:
                continue

            same_mode = mod_inst._usage_mode == self._usage_mode
            overlapping_execs = bool(
                on_executables.intersection(mod_inst._on_executables)
            )

            if conflict_value == MODIFIER_CONFLICT.name_only:
                _raise_conflict(mod_inst, mod_idx, "name")
            elif conflict_value == MODIFIER_CONFLICT.name_mode and same_mode:
                _raise_conflict(
                    mod_inst, mod_idx, "name and mode", include_mode=True
                )
            elif (
                conflict_value == MODIFIER_CONFLICT.name_executables
                and overlapping_execs
            ):
                _raise_conflict(
                    mod_inst,
                    mod_idx,
                    "name and overlapping on_executable",
                    include_executables=True,
                )
            elif (
                conflict_value == MODIFIER_CONFLICT.name_mode_executables
                and same_mode
                and overlapping_execs
            ):
                _raise_conflict(
                    mod_inst,
                    mod_idx,
                    "name, mode, and overlapping on_executable",
                    include_mode=True,
                    include_executables=True,
                )

            if self.selected_version != mod_inst.selected_version:
                _raise_conflict(
                    mod_inst,
                    mod_idx,
                    "name and different version numbers",
                    include_version=True,
                )

    def config_str(
        self,
        index=None,
        include_mode=False,
        include_executables=False,
        include_version=False,
        indent=0,
    ):
        """Construct a string representation of this modifier's configuration

        Args:
            index (int): Index of this modifier to include if provided
            include_mode (bool): Whether to include the mode of the modifier in the configuration or not
            include_executables (bool): Whether to include the on_executables attribute or not
            include_version (bool): Whether to include the version attribute or not
            indent (int): Number of spaces to prefix the config with

        Returns:
            (str) String representation of the modifier's configuration
        """
        indentation = " " * indent
        out_str = f"{indentation}Name: {self.name}\n"
        if include_version:
            out_str += f"{indentation}Version: {str(self.selected_version)}\n"
        if index is not None:
            out_str += f"{indentation}Index: {index}\n"
        if include_mode:
            out_str += f"{indentation}Mode: {self._usage_mode}\n"
        if include_executables and self._on_executables:
            out_str += f"{indentation}On Executables\n"
            for exec in self._on_executables:
                out_str += f"{indentation}- {exec}\n"
        return out_str

    def define_variable(self, var_name, var_value):
        """Define a variable within this modifier's expander instance"""
        self.expander._variables[var_name] = var_value

    def modify_experiment(self, app):
        """Stubbed method to allow modification of experiment variables before
        an experiment is completely defined.

        This can be used to define things like n_ranks and have it influence
        the name of the resulting experiment.
        """

    def modded_variables(self, app, extra_vars=None):
        if not self.variable_modifications:
            return {}

        mods = {}

        if extra_vars is None:
            extra_vars = {}

        exp_variants = self.experiment_variants(allow_caching=False)

        for when_set, var_mod_dict in self.variable_modifications.items():
            if not self.expander.satisfies(when_set, exp_variants):
                continue

            for var, var_mods in var_mod_dict.items():
                for var_mod in var_mods:
                    if var_mod.method in ["append", "prepend"]:
                        if var in mods:
                            prev_val = mods[var]
                        elif var in extra_vars:
                            prev_val = extra_vars[var]
                        else:
                            prev_val = app.variables.get(var, "")

                        sep = var_mod.separator if prev_val else ""

                        if var_mod.method == "append":
                            mods[var] = (
                                f"{prev_val}{sep}{var_mod.modification}"
                            )
                        else:  # method == prepend
                            mods[var] = (
                                f"{var_mod.modification}{sep}{prev_val}"
                            )
                    else:  # method == set
                        mods[var] = var_mod.modification

        return mods

    def applies_to_executable(self, executable):
        """Check if this modifier applies to a given executable name."""
        if any(
            fnmatch.fnmatch(executable, pattern)
            for pattern in self._on_executables
        ):
            return True

        return bool(self._mod_regex.match(executable))

    def executable_modifier_applied(self, exec_mod):
        """Check if an executable modifier has been applies alerady


        Returns:
            (bool): True if the executable modifier has been applied. False otherwise
        """
        return exec_mod in self._executable_modification_applied

    def executable_modifier_usage_filter(filter_name: str):
        """Decorator for registering a usage filter for executable modifiers"""

        def _decorator(decorated_function):
            if not hasattr(decorated_function, "_ramble_attributes"):
                decorated_function._ramble_attributes = {}
            decorated_function._ramble_attributes["filter_name"] = filter_name
            return decorated_function

        return _decorator

    @executable_modifier_usage_filter("once")
    def filter_once(self, exec_mod, executable) -> bool:
        """Usage filter for only allowing an executable modifier to be applied
        once in an experiment"""
        return not self.executable_modifier_applied(exec_mod)

    @executable_modifier_usage_filter("first_mpi")
    def filter_first_mpi(self, exec_mod, executable) -> bool:
        """Usage filter for only applying executable modifier to the first MPI
        executable in an experiment"""
        return executable.mpi and not self.executable_modifier_applied(
            exec_mod
        )

    @executable_modifier_usage_filter("all_mpi")
    def filter_all_mpi(self, exec_mod, executable) -> bool:
        """Usage filter for applying an executalbe modifier to only MPI
        executables in an experiment"""
        return executable.mpi

    def get_executable_modifier_filter(self, filter_name):
        """Get the filter function for a usage filter (by name)

        Args:
            filter_name (str): Name of usage filter to extract for filtering executable modifier

        Returns:
            Reference to function, if found. None otherwise"""

        if filter_name is None or filter_name == "None":
            return None

        filter_names = set()
        for attr in dir(self):
            method = getattr(self, attr)

            if callable(method):
                method_attributes = getattr(method, "_ramble_attributes", {})
                test_filter_name = None
                if "filter_name" in method_attributes:
                    test_filter_name = method_attributes["filter_name"]
                filter_names.add(test_filter_name)
                if filter_name == test_filter_name:
                    return method

        logger.die(
            f"When extracting a usage_filter for an executable_modifier "
            f"on modifier {self.name} "
            f"the filter {filter_name} does not exist. Registered filters are: \n"
            f"{filter_names}"
        )

    def executable_modification_applies(
        self, exec_mod, filter_name, executable
    ):
        """Determine if an executable modifier applies to an executable or not

        Args:
            exec_mod (str): Name of executable modifier
            filter_name (str): Name of usage filter to apply
            executable: CommandExecutable object to check if exec_mod applies to

        """
        apply = True

        filter_func = self.get_executable_modifier_filter(filter_name)

        if filter_func is not None:
            apply = filter_func(exec_mod, executable)

        return apply

    def _build_monitor_stop_function(
        self, stop_func, pid_var, kill_cmd, signal_name, kill_timeout
    ):
        """Build POSIX shell lines defining a monitor stop helper function."""

        def _send_signal(sig, indent):
            return [
                f'{indent}_kids=$(pgrep -P "$_pid" 2>/dev/null || true)',
                (
                    f'{indent}[ -n "$_kids" ] && '
                    f"{kill_cmd} -{sig} $_kids 2>/dev/null || true"
                ),
                f'{indent}{kill_cmd} -{sig} "$_pid" 2>/dev/null || true',
            ]

        lines = [
            f"{stop_func}() {{",
            f'    if [ -z "${{{pid_var}:-}}" ]; then return 0; fi',
            f'    _pid="${pid_var}"; {pid_var}=""',
        ]
        lines.extend(_send_signal(signal_name, "    "))

        if kill_timeout > 0:
            lines.extend(
                [
                    f'    if {kill_cmd} -0 "$_pid" 2>/dev/null; then',
                    f"        sleep {kill_timeout}",
                    f'        if {kill_cmd} -0 "$_pid" 2>/dev/null; then',
                ]
            )
            lines.extend(_send_signal("KILL", "            "))
            lines.extend(["        fi", "    fi"])

        lines.append("}")
        return lines

    def build_executable_monitor(
        self,
        executable_name,
        name,
        command,
        log=None,
        executable_name_regex=None,
        append=False,
        stop_signal="TERM",
        kill_prefix="",
        kill_timeout=0,
    ):
        """Build pre and post CommandExecutables for a background monitor.

        Args:
            executable_name (str): Name of the target application executable.
            name (str): Monitor identifier used to derive shell variable names
                and the default log file name.
            command (str): Command template to run in the background.
            log (str | None): Optional log file path template. Supports
                ``{executable_name}`` and ``{hostname}``.
            executable_name_regex (str | None): Optional regex template
                matched against ``executable_name``.
            append (bool): If True, append monitor output using ``>>`` instead
                of overwriting with ``>``.
            stop_signal (str): Signal name used to stop the monitor process.
            kill_prefix (str): Optional command prefix before ``kill``, such as
                ``"{sudo_prefix}"``.
            kill_timeout (int): Seconds to wait after ``stop_signal`` before
                sending ``KILL`` if the monitor is still running.

        Returns:
            (list, list): Lists of ``CommandExecutable`` objects to prepend
                and append around the target executable.
        """
        # Only monitor executables whose names match the regex.
        if executable_name_regex is not None:
            expanded_regex = self.expander.expand_var(executable_name_regex)
            if not expanded_regex or not re.match(
                expanded_regex, executable_name
            ):
                return [], []

        # Derive shell-safe names from the modifier and monitor names.
        safe_mod = re.sub(r"\W+", "_", self.name or "").strip("_")
        safe_mon = re.sub(r"\W+", "_", name).strip("_") or "monitor"
        safe_name = f"{safe_mod}__{safe_mon}" if safe_mod else safe_mon
        if safe_name[0].isdigit():
            safe_name = f"monitor_{safe_name}"
        log_var = f"{safe_name}_log"
        pid_var = f"{safe_name}_pid"
        stop_func = f"_ramble_stop_{safe_name}"

        # Normalize redirect, signal, and optional kill prefix.
        redirect_op = ">>" if append else ">"
        signal_name = stop_signal.lstrip("-")
        prefix = self.expander.expand_var(kill_prefix or "").strip()
        kill_cmd = f"{prefix} kill" if prefix else "kill"

        # Determine which shell this experiment uses.
        shell = ramble.config.get("config:shell")
        base_shell = ramble.util.shell_utils.get_compatible_base_shell(shell)
        last_pid_str = ramble.util.shell_utils.last_pid_var(shell)

        # Use the given log path or fall back to the default filename.
        log_template = log or (
            f"{{experiment_run_dir}}/{name}_"
            "{executable_name}_{hostname}.out"
        )
        # {hostname} is not a Ramble keyword; expand to shell command sub.
        if "{hostname}" in log_template or "{hostname}" in command:
            hostname_str = ramble.util.shell_utils.cmd_sub_str(
                shell, "uname -n"
            )
            log_template = log_template.replace("{hostname}", hostname_str)
            command = command.replace("{hostname}", hostname_str)

        pre_template = [
            f'{log_var}="{log_template}"',
            f'{command} {redirect_op} "${log_var}" 2>&1 &',
            f"{pid_var}={last_pid_str}",
        ]

        # POSIX functions and traps are only supported on sh-compatible shells.
        if base_shell == "sh":
            pre_template.extend(
                self._build_monitor_stop_function(
                    stop_func=stop_func,
                    pid_var=pid_var,
                    kill_cmd=kill_cmd,
                    signal_name=signal_name,
                    kill_timeout=kill_timeout,
                )
            )
            # Track cleanup helpers together so multiple monitors do not
            # clobber each other's trap; INT/TERM exit to trigger EXIT.
            pre_template.extend(
                [
                    (
                        "_ramble_monitor_cleanups="
                        f'"${{_ramble_monitor_cleanups:-}} {stop_func}"'
                    ),
                    (
                        "trap 'for _fn in $_ramble_monitor_cleanups; "
                        'do "$_fn"; done\' EXIT'
                    ),
                    "trap 'exit 130' INT",
                    "trap 'exit 143' TERM",
                ]
            )
            post_template = [stop_func]
        else:
            post_template = [
                f'{kill_cmd} -{signal_name} "${pid_var}" 2>/dev/null || true'
            ]
        pre_cmds = [
            CommandExecutable(
                f"start-monitor-{name}-{executable_name}",
                template=pre_template,
                mpi=False,
                redirect="",
                output_capture="",
            )
        ]
        post_cmds = [
            CommandExecutable(
                f"stop-monitor-{name}-{executable_name}",
                template=post_template,
                mpi=False,
                redirect="",
                output_capture="",
            )
        ]
        return pre_cmds, post_cmds

    def apply_executable_modifiers(
        self, executable_name, executable, app_inst=None
    ):
        """Apply all executable modifiers and monitors to an executable

        Args:
            executable_name (str): Name of executable
            executable: CommandExecutable object
            app_inst: Instance of application object

        Returns
            (list, list): List of CommandExecutable objects that occur before
                          and after (respectively) to the input executable.
        """
        pre_execs = []
        post_execs = []
        for when_set, exec_mods in self.executable_modifiers.items():
            if self.satisfy_when(when_set):
                for exec_mod, mod_conf in exec_mods.items():
                    if self.executable_modification_applies(
                        exec_mod, mod_conf["usage_filter"], executable
                    ):
                        self._executable_modification_applied.add(exec_mod)
                        mod_func = getattr(self, exec_mod)

                        pre_exec, post_exec = mod_func(
                            executable_name, executable, app_inst=app_inst
                        )

                        pre_execs.extend(pre_exec)
                        post_execs.extend(post_exec)

        for when_set, exec_monitors in self.executable_monitors.items():
            if self.satisfy_when(when_set):
                for mon_name, mon_conf in exec_monitors.items():
                    mon_key = f"executable_monitor:{mon_name}"
                    if self.executable_modification_applies(
                        mon_key, mon_conf["usage_filter"], executable
                    ):
                        command = mon_conf["command"]
                        if callable(command):
                            command = command(
                                self,
                                executable_name,
                                executable,
                                app_inst=app_inst,
                            )
                            if not command:
                                continue
                        pre_exec, post_exec = self.build_executable_monitor(
                            executable_name=executable_name,
                            name=mon_name,
                            command=command,
                            log=mon_conf["log"],
                            executable_name_regex=mon_conf[
                                "executable_name_regex"
                            ],
                            append=mon_conf["append"],
                            stop_signal=mon_conf["stop_signal"],
                            kill_prefix=mon_conf["kill_prefix"],
                            kill_timeout=mon_conf["kill_timeout"],
                        )
                        if pre_exec or post_exec:
                            self._executable_modification_applied.add(mon_key)
                            pre_execs.extend(pre_exec)
                            post_execs.extend(post_exec)

        return pre_execs, post_execs

    def all_env_var_modifications(self):
        for when_set, env_var_mods in self.env_var_modifications.items():
            if not self.satisfy_when(when_set):
                continue

            yield from env_var_mods.values()

    def all_package_manager_requirements(self):
        for when_set in self.package_manager_requirements:
            if not self.satisfy_when(when_set):
                continue

            yield from self.package_manager_requirements[when_set]

    def no_expand_vars(self):
        """Iterator over non-expandable variables in current mode

        Yields:
            (str): Variable name
        """

        for when_key, var_list in self.object_variables.items():
            if not self.satisfy_when(when_key):
                continue

            for var in var_list:
                if not var.expandable:
                    yield var.name

    def artifact_inventory(self, workspace, app_inst=None):
        """Return an inventory of modifier artifacts

        Artifact inventories are up to the individual modifier to define the
        format of.

        This will then show up in an experiment inventory.

        Returns:
            (Any) Artifact inventory for this modifier
        """

        return

    def _prepare_analysis(self, workspace):
        """Hook to perform analysis that a modifier defines.

        This function allows modifier definitions to inject their own
        processing to output files, before FOMs are extracted.
        """
