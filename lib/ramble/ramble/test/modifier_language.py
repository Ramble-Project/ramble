# Copyright 2022-2026 The Ramble Authors
#
# Licensed under the Apache License, Version 2.0 <LICENSE-APACHE or
# https://www.apache.org/licenses/LICENSE-2.0> or the MIT license
# <LICENSE-MIT or https://opensource.org/licenses/MIT>, at your
# option. This file may not be copied, modified, or distributed
# except according to those terms.
"""Perform tests of the Application class"""

from typing import FrozenSet

import deprecation
import pytest

import ramble.language.language_helpers
from ramble.error import DirectiveError
from ramble.modkit import *  # noqa

mod_types = [ModifierBase, BasicModifier]  # noqa: F405

_FS: FrozenSet[str] = frozenset()


@deprecation.fail_if_not_removed
@pytest.mark.parametrize("mod_class", mod_types)
def test_modifier_type_features(mod_class):
    mod_path = "/path/to/mod"
    test_mod = mod_class(mod_path)
    assert hasattr(test_mod, "figure_of_merit_contexts")
    assert hasattr(test_mod, "archive_patterns")
    assert hasattr(test_mod, "figures_of_merit")
    assert hasattr(test_mod, "modes")
    assert hasattr(test_mod, "variable_modifications")
    assert hasattr(test_mod, "software_specs")
    assert hasattr(test_mod, "compilers")
    assert hasattr(test_mod, "required_packages")
    assert hasattr(test_mod, "success_criteria")
    assert hasattr(test_mod, "builtins")
    assert hasattr(test_mod, "executable_modifiers")
    assert hasattr(test_mod, "executable_monitors")
    assert hasattr(test_mod, "env_var_modifications")
    assert hasattr(test_mod, "maintainers")
    assert hasattr(test_mod, "package_manager_configs")


def add_mode(mod_inst, mode_num=1):
    mode_name = f"TestMode{mode_num}"
    mode_desc = "This is a test mode"

    mod_inst.mode(mode_name, description=mode_desc)

    mode_def = {"name": mode_name, "description": mode_desc}

    return mode_def


@pytest.mark.parametrize("mod_class", mod_types)
def test_mode_directive(mod_class):
    test_defs = []

    mod_inst = mod_class("/not/a/path")
    test_defs.append(add_mode(mod_inst).copy())

    assert hasattr(mod_inst, "modes")
    for test_def in test_defs:
        mode_name = test_def["name"]
        assert mode_name in mod_inst.modes
        assert "description" in mod_inst.modes[mode_name]
        assert mod_inst.modes[mode_name]["description"] == test_def["description"]


def add_variable_modification(mod_inst, var_mod_num=1):
    var_mod_name = f"variable_{var_mod_num}"
    var_mod_mod = "test_append"
    var_mod_method = "append"
    var_mod_mode = "test_mode"
    var_mod_modes = ["another_mode1", "another_mode2"]

    var_mod_def = {
        "name": var_mod_name,
        "modification": var_mod_mod,
        "method": var_mod_method,
        "mode": var_mod_mode,
        "modes": var_mod_modes.copy(),
    }

    mod_inst.variable_modification(
        var_mod_name, var_mod_mod, var_mod_method, mode=var_mod_mode, modes=var_mod_modes
    )

    return var_mod_def


@pytest.mark.parametrize("mod_class", mod_types)
def test_variable_modification_directive(mod_class):
    test_defs = []

    mod_inst = mod_class("/not/a/path")
    test_defs.append(add_variable_modification(mod_inst).copy())
    test_defs.append(add_variable_modification(mod_inst, 2).copy())
    test_defs.append(add_variable_modification(mod_inst).copy())

    expected_attrs = ["modification", "method"]

    assert hasattr(mod_inst, "variable_modifications")

    when_conditions = 0
    mod_count = 0
    for when_set in mod_inst.variable_modifications:
        when_conditions += len(when_set)
        for var_name in mod_inst.variable_modifications[when_set]:
            for _ in mod_inst.variable_modifications[when_set][var_name]:
                mod_count += 1
    assert mod_count == 9  # 3 calls * 3 modes per call = 9 modifications
    assert when_conditions == 3  # 3 unique modes = 3 when sets, each of length 1

    for test_def in test_defs:
        var_name = test_def["name"]

        # Check all modes (single mode + list of modes)
        modes_to_check = [test_def["mode"]] + test_def["modes"]

        for mode_name in modes_to_check:
            mode_when = f"{mod_inst.name}_mode={mode_name}"
            found_mode_when_set = False
            for when_set in mod_inst.variable_modifications:
                if mode_when in when_set:
                    found_mode_when_set = True
                    assert var_name in mod_inst.variable_modifications[when_set]
                    found_match = False
                    for modification in mod_inst.variable_modifications[when_set][var_name]:
                        match = True
                        for attr in expected_attrs:
                            if test_def[attr] != getattr(modification, attr):
                                match = False
                        if match:
                            found_match = True
                    assert found_match
            assert found_mode_when_set


@pytest.mark.parametrize("mod_class", mod_types)
def test_variable_modification_invalid_method(mod_class):
    var_mod_name = "invalid_method_variable"
    var_mod_mod = "invalid_method_mod"
    var_mod_method = "invalid"
    var_mod_mode = "invalid_method_mode"

    with pytest.raises(
        DirectiveError, match="variable_modification directive given an invalid method"
    ):
        mod_inst = mod_class("/not/a/path")
        mod_inst.variable_modification(
            var_mod_name, var_mod_mod, var_mod_method, mode=var_mod_mode
        )


@pytest.mark.parametrize("mod_class", mod_types)
def test_variable_modification_modeless(mod_class):
    var_mod_name = "modeless_variable"
    var_mod_mod = "modeless_mod"
    var_mod_method = "set"

    mod_inst = mod_class("/not/a/path")
    mod_inst.variable_modification(var_mod_name, var_mod_mod, var_mod_method)

    assert frozenset() in mod_inst.variable_modifications
    assert var_mod_name in mod_inst.variable_modifications[frozenset()]


def add_software_spec(mod_inst, spec_num=1):
    spec_name = f"SoftwarePackage{spec_num}"
    pkg_spec = "pkg@1.1 target=x86_64"
    compiler_spec = "pkg@1.1"
    compiler = "gcc9"

    spec_def = {
        "name": spec_name,
        "pkg_spec": pkg_spec,
        "compiler_spec": compiler_spec,
        "compiler": compiler,
    }

    mod_inst.software_spec(spec_name, pkg_spec, compiler_spec, compiler)

    return spec_def


@pytest.mark.parametrize("mod_class", mod_types)
def test_software_spec_directive(mod_class):
    test_defs = []

    mod_inst = mod_class("/not/a/path")
    test_defs.append(add_software_spec(mod_inst).copy())

    expected_attrs = ["pkg_spec", "compiler_spec", "compiler"]

    assert hasattr(mod_inst, "software_specs")

    for test_def in test_defs:
        spec_name = test_def["name"]

        assert spec_name in mod_inst.software_specs
        for attr in expected_attrs:
            assert hasattr(mod_inst.software_specs[spec_name][0], attr)
            assert test_def[attr] == getattr(mod_inst.software_specs[spec_name][0], attr)


def add_compiler(mod_inst, spec_num=1):
    spec_name = f"CompilerPackage{spec_num}"
    pkg_spec = "compiler@1.1 target=x86_64"
    compiler_spec = "compiler@1.1"
    compiler = None

    spec_def = {
        "name": spec_name,
        "pkg_spec": pkg_spec,
        "compiler_spec": compiler_spec,
        "compiler": compiler,
    }

    mod_inst.define_compiler(spec_name, pkg_spec, compiler_spec, compiler)

    return spec_def


@pytest.mark.parametrize("mod_class", mod_types)
def test_define_compiler_directive(mod_class):
    test_defs = []

    mod_inst = mod_class("/not/a/path")
    test_defs.append(add_compiler(mod_inst).copy())

    expected_attrs = ["pkg_spec", "compiler_spec", "compiler"]

    assert hasattr(mod_inst, "compilers")

    for test_def in test_defs:
        spec_name = test_def["name"]

        assert spec_name in mod_inst.compilers
        for attr in expected_attrs:
            assert hasattr(mod_inst.compilers[spec_name][0], attr)
            assert test_def[attr] == getattr(mod_inst.compilers[spec_name][0], attr)


def add_required_package(mod_inst, pkg_num=1):
    pkg_name = f"RequiredPackage{pkg_num}"

    pkg_def = {
        "name": pkg_name,
    }

    mod_inst.required_package(pkg_name)

    return pkg_def


@pytest.mark.parametrize("mod_class", mod_types)
def test_required_package_directive(mod_class):
    test_defs = []

    mod_inst = mod_class("/not/a/path")
    test_defs.append(add_required_package(mod_inst).copy())

    assert hasattr(mod_inst, "required_packages")

    for test_def in test_defs:
        pkg_name = test_def["name"]

        assert pkg_name in mod_inst.required_packages


def add_figure_of_merit_context(mod_inst, context_num=1):
    name = f"FOMContext{context_num}"
    regex = "test(?P<test>[fom]+)regex"
    output_format = "{test}"

    context_def = {
        "name": name,
        "regex": regex,
        "output_format": output_format,
    }

    mod_inst.figure_of_merit_context(name, regex, output_format)

    return context_def


@pytest.mark.parametrize("mod_class", mod_types)
def test_figure_of_merit_context_directive(mod_class):
    test_defs = []

    mod_inst = mod_class("/not/a/path")
    test_defs.append(add_figure_of_merit_context(mod_inst).copy())

    expected_attrs = ["regex", "output_format"]

    assert hasattr(mod_inst, "figure_of_merit_contexts")

    for test_def in test_defs:
        name = test_def["name"]

        assert name in mod_inst.figure_of_merit_contexts[_FS]
        for attr in expected_attrs:
            assert attr in mod_inst.figure_of_merit_contexts[_FS][name]
            assert test_def[attr] == mod_inst.figure_of_merit_contexts[_FS][name][attr]


def add_figure_of_merit(mod_inst, context_num=1):
    name = f"FOM{context_num}"
    log_file = "{log_file}"
    fom_regex = "test(?P<test>[fom]+)regex"
    group_name = "test"
    units = "none"
    contexts = ["a", "b", "c"]

    fom_def = {
        "name": name,
        "log_file": log_file,
        "regex": fom_regex,
        "group_name": group_name,
        "units": units,
        "contexts": contexts.copy(),
    }

    for _ in contexts:
        mod_inst.figure_of_merit(
            name,
            fom_regex=fom_regex,
            group_name=group_name,
            units=units,
            log_file=log_file,
            contexts=contexts,
        )

    return fom_def


@pytest.mark.parametrize("mod_class", mod_types)
def test_figure_of_merit_directive(mod_class):
    test_defs = []

    _FS = frozenset()

    mod_inst = mod_class("/not/a/path")
    test_defs.append(add_figure_of_merit(mod_inst).copy())

    expected_attrs = ["log_file", "regex", "group_name", "units", "contexts"]

    assert hasattr(mod_inst, "figures_of_merit")

    for test_def in test_defs:
        name = test_def["name"]
        context_key = frozenset(test_def["contexts"])

        assert name in mod_inst.figures_of_merit[_FS][context_key]
        for attr in expected_attrs:
            assert attr in mod_inst.figures_of_merit[_FS][context_key][name]
            assert test_def[attr] == mod_inst.figures_of_merit[_FS][context_key][name][attr]


def add_archive_pattern(mod_inst, archive_num=1):
    pattern = f"my_archive{archive_num}.*"

    mod_inst.archive_pattern(pattern)

    return pattern


@pytest.mark.parametrize("mod_class", mod_types)
def test_archive_pattern_directive(mod_class):
    test_defs = []

    mod_inst = mod_class("/not/a/path")
    test_defs.append(add_archive_pattern(mod_inst))

    assert hasattr(mod_inst, "archive_patterns")

    for test_def in test_defs:
        pattern = test_def

        assert pattern in mod_inst.archive_patterns[frozenset()]
        assert pattern == mod_inst.archive_patterns[frozenset()][pattern]


def add_executable_modifier(mod_inst, exec_mod_num=1):
    mod_name = f"exec_mod{exec_mod_num}"

    mod_inst.executable_modifier(mod_name)

    return mod_name


@pytest.mark.parametrize("mod_class", mod_types)
def test_executable_modifier_directive(mod_class):
    test_defs = []

    mod_inst = mod_class("/not/a/path")
    test_defs.append(add_executable_modifier(mod_inst))

    assert hasattr(mod_inst, "executable_modifiers")

    for test_def in test_defs:
        mod_name = test_def

        assert mod_name in mod_inst.executable_modifiers[frozenset()]


@pytest.mark.parametrize("mod_class", mod_types)
def test_executable_monitor_directive(mod_class):
    mod_inst = mod_class("/not/a/path")
    mod_inst.executable_monitor(
        "sampler",
        command="mpstat 10",
        log="{experiment_run_dir}/custom_{executable_name}_{hostname}.out",
        executable_name_regex="sleep",
        usage_filter="once",
        append=True,
        stop_signal="INT",
        kill_prefix="{sudo_prefix}",
        kill_timeout=2,
        when=["+enable_monitor"],
    )

    def _dynamic_cmd(self, exe_name, exe, app_inst=None):
        return f"watch {exe_name}"

    mod_inst.executable_monitor("dynamic", command=_dynamic_cmd)

    assert hasattr(mod_inst, "executable_monitors")
    when_key = frozenset(["+enable_monitor"])
    assert "sampler" in mod_inst.executable_monitors[when_key]
    mon_conf = mod_inst.executable_monitors[when_key]["sampler"]
    assert mon_conf["command"] == "mpstat 10"
    assert mon_conf["log"] == "{experiment_run_dir}/custom_{executable_name}_{hostname}.out"
    assert mon_conf["executable_name_regex"] == "sleep"
    assert mon_conf["usage_filter"] == "once"
    assert mon_conf["append"] is True
    assert mon_conf["stop_signal"] == "INT"
    assert mon_conf["kill_prefix"] == "{sudo_prefix}"
    assert mon_conf["kill_timeout"] == 2
    assert mon_conf["when"] == ["+enable_monitor"]

    dyn_conf = mod_inst.executable_monitors[frozenset()]["dynamic"]
    assert dyn_conf["command"] is _dynamic_cmd
    assert dyn_conf["append"] is False
    assert dyn_conf["stop_signal"] == "TERM"
    assert dyn_conf["kill_prefix"] == ""
    assert dyn_conf["kill_timeout"] == 0


@pytest.mark.parametrize("mod_class", mod_types)
@pytest.mark.parametrize(
    "name,kwargs,expected_msg",
    [
        ("", {"command": "mpstat 10"}, "requires a non-empty name"),
        ("sampler", {"command": ""}, "requires a non-empty command"),
        ("sampler", {"command": 123}, "requires a non-empty command string or callable"),
        (
            "sampler",
            {"command": "mpstat 10", "append": "false"},
            "requires a boolean append value",
        ),
        (
            "sampler",
            {"command": "mpstat 10", "stop_signal": ""},
            "requires a non-empty stop_signal",
        ),
        (
            "sampler",
            {"command": "mpstat 10", "stop_signal": "-"},
            "requires a non-empty stop_signal",
        ),
        (
            "sampler",
            {"command": "mpstat 10", "stop_signal": 15},
            "requires a non-empty stop_signal",
        ),
        (
            "sampler",
            {"command": "mpstat 10", "kill_timeout": -1},
            "requires a non-negative integer kill_timeout",
        ),
        (
            "sampler",
            {"command": "mpstat 10", "kill_timeout": True},
            "requires a non-negative integer kill_timeout",
        ),
    ],
)
def test_executable_monitor_directive_errors(mod_class, name, kwargs, expected_msg):
    mod_inst = mod_class("/not/a/path")
    with pytest.raises(DirectiveError, match=expected_msg):
        mod_inst.executable_monitor(name, **kwargs)


def add_env_var_modification(mod_inst, env_var_mod_num=1):
    mod_name = f"env_var_mod_{env_var_mod_num}"
    mod_val = f"value_{env_var_mod_num}"
    mod_method = "set"
    mod_mode = "env_var_mod_mode"

    test_defs = {"name": mod_name, "modification": mod_val, "method": mod_method, "mode": mod_mode}

    mod_inst.env_var_modification(mod_name, mod_val, mode=mod_mode)

    return test_defs


@pytest.mark.parametrize("mod_class", mod_types)
def test_env_var_modification_directive(mod_class):
    test_defs = []

    mod_inst = mod_class("/not/a/path")
    test_defs.append(add_env_var_modification(mod_inst))

    assert hasattr(mod_inst, "env_var_modifications")

    for test_def in test_defs:
        mode = test_def["mode"]
        name = test_def["name"]

        mode_when = frozenset([f"{mod_inst.name}_mode={mode}"])

        assert name in mod_inst.env_var_modifications[mode_when]
        env_var_mod = mod_inst.env_var_modifications[mode_when][name]
        assert test_def["modification"] == env_var_mod.set[name]


def add_modifier_variable(mod_inst, mod_var_num=1):
    var_name = f"mod_var_{mod_var_num}"
    var_default = f"default_{mod_var_num}"
    var_desc = f"Test variable {mod_var_num}"
    var_mode = "mod_var_mode"

    test_defs = {
        "name": var_name,
        "default": var_default,
        "description": var_desc,
        "mode": var_mode,
    }

    mod_inst.modifier_variable(var_name, default=var_default, description=var_desc, mode=var_mode)

    return test_defs


@pytest.mark.parametrize("mod_class", mod_types)
def test_modifier_variable_directive(mod_class):
    test_defs = []

    mod_inst = mod_class("/invalid/mock-test-mod/path.py")
    test_defs.append(add_modifier_variable(mod_inst))

    for test_def in test_defs:
        found = False

        for when_set, var_list in mod_inst.object_variables.items():
            for var in var_list:
                if var.name == test_def["name"]:
                    mode_variant = f"{mod_inst.name}_mode={test_def['mode']}"
                    assert mode_variant in when_set
                    assert test_def["description"] == var.description
                    assert test_def["default"] == var.default
                    found = True
        assert found


@pytest.mark.parametrize("mod_class", mod_types)
def test_modifier_class_attributes(mod_class):
    mod_inst = mod_class("/not/a/path")
    mod_copy = mod_inst.copy()

    mod_copy.mode("added_mode", description="Mode added to test attributes")

    assert "added_mode" in mod_copy.modes
    assert "added_mode" not in mod_inst.modes


@pytest.mark.parametrize("mod_class", mod_types)
def test_merge_conditions_creates_when_list(mod_class):
    mod_inst = mod_class("/invalid/test-mod/path.py")
    for i in range(4):
        mod_inst.mode(f"mode_{i}", description="mode")

    when_lists = ramble.language.language_helpers.merge_conditions(
        mod_inst,
        "test_merge_conditions",
        "mode",
        "modes",
        mode="mode_0",
        modes=["mode_1", "mode_2"],
        when=["test-mod_mode=mode_3"],
    )

    expected_modes = ["mode_0", "mode_1", "mode_2"]
    assert len(when_lists) == 3
    for i, mode_name in enumerate(expected_modes):
        assert f"{mod_inst.name}_mode={mode_name}" in when_lists[i]
        assert "test-mod_mode=mode_3" in when_lists[i]


def test_modifier_conflict_usage_error():
    class BrokenModifier(BasicModifier):  # noqa: F405
        name = "broken-modifier"

    broken_mod = BrokenModifier("/not/a/path")

    err_str = (
        "modifier_conflict directive on modifier broken-modifier was given "
        "an invalid value for the conflict_type argument."
        "This argument needs to be an integer or string based on the MODIFIER_CONFLICT enum.\n"
        "The provided value was 80"
    )
    with pytest.raises(DirectiveError, match=err_str):
        broken_mod.modifier_conflict(80)
