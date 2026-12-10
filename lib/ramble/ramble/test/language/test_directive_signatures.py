# Copyright 2022-2026 The Ramble Authors
#
# Licensed under the Apache License, Version 2.0 <LICENSE-APACHE or
# https://www.apache.org/licenses/LICENSE-2.0> or the MIT license
# <LICENSE-MIT or https://opensource.org/licenses/MIT>, at your
# option. This file may not be copied, modified, or distributed
# except according to those terms.

import inspect

import pytest

import ramble.language.application_language as app_lang
import ramble.language.modifier_language as mod_lang
import ramble.language.package_manager_language as pm_lang
import ramble.language.platform_language as plat_lang
import ramble.language.shared_language as shared_lang
import ramble.language.system_language as sys_lang
import ramble.language.utility_language as util_lang
import ramble.language.workflow_manager_language as wm_lang
from ramble.language.language_base import DirectiveMeta
from ramble.util.output_capture import OUTPUT_CAPTURE

ALL_LANGUAGE_MODULES = (
    shared_lang,
    app_lang,
    mod_lang,
    pm_lang,
    wm_lang,
    plat_lang,
    sys_lang,
    util_lang,
)


def test_all_registered_directives_have_docstrings():
    """Verify every registered directive across all language modules has a docstring."""
    # Ensure all language modules are imported (referenced via ALL_LANGUAGE_MODULES)
    assert len(ALL_LANGUAGE_MODULES) == 8

    missing_docs = [
        name
        for name, func in DirectiveMeta._directive_functions.items()
        if not inspect.getdoc(func)
    ]

    assert not missing_docs, f"Directives missing docstrings: {sorted(missing_docs)}"


@pytest.mark.parametrize(
    "directive_fn,expect_allow_extension",
    [
        (app_lang.executable, True),
        (shared_lang.edit_file, True),
        (shared_lang.patch_file, True),
        (app_lang.stage_files, False),
    ],
)
def test_executable_directives_expose_command_executable_kwargs(
    directive_fn, expect_allow_extension
):
    """Executable-creating directives explicitly expose CommandExecutable keyword-only args."""
    sig = inspect.signature(directive_fn)
    expected_kwonly = (
        "use_mpi",
        "mpi",
        "variables",
        "redirect",
        "output_capture",
        "run_in_background",
    )
    if expect_allow_extension:
        expected_kwonly = expected_kwonly + ("allow_extension",)

    for param_name in expected_kwonly:
        assert param_name in sig.parameters
        assert sig.parameters[param_name].kind == inspect.Parameter.KEYWORD_ONLY


def test_executable_directive_forwards_explicit_kwargs():
    """Verify executable directive forwards explicit keyword-only arguments cleanly."""

    class MockApp(metaclass=DirectiveMeta):
        name = "mock_exec_app"
        origin_type = "application"
        __module__ = "ramble.app"
        _language_types = ("shared", "application")

        app_lang.executable(
            "run",
            "echo hi",
            use_mpi=True,
            variables={"foo": "bar"},
            redirect="{experiment_run_dir}/custom.out",
            output_capture=OUTPUT_CAPTURE.STDERR,
            run_in_background=True,
            allow_extension=True,
        )

    app = MockApp()
    exe = app.executables[frozenset()]["run"]
    assert exe.mpi is True
    assert exe.variables == {"foo": "bar"}
    assert exe.redirect == "{experiment_run_dir}/custom.out"
    assert exe.output_capture == OUTPUT_CAPTURE.STDERR
    assert exe.run_in_background is True
    assert exe.allow_extension is True


def test_edit_and_patch_file_forward_when_and_executable_kwargs():
    """Verify edit_file and patch_file preserve when and forward CommandExecutable args."""

    class MockFileApp(metaclass=DirectiveMeta):
        name = "mock_file_app"
        origin_type = "application"
        __module__ = "ramble.app"
        _language_types = ("shared", "application")

        shared_lang.edit_file(
            "edit_cfg",
            "config.in",
            match="foo",
            replace="bar",
            when=["+enable_edit"],
            redirect="{experiment_run_dir}/edit.out",
            output_capture=OUTPUT_CAPTURE.STDERR,
        )
        shared_lang.patch_file(
            "patch_cfg",
            "config.in",
            "fix.patch",
            when=["+enable_patch"],
            redirect="{experiment_run_dir}/patch.out",
            output_capture=OUTPUT_CAPTURE.STDOUT,
        )

    app = MockFileApp()
    edit_exe = app.executables[frozenset(["+enable_edit"])]["edit_cfg"]
    assert edit_exe.when == ["+enable_edit"]
    assert edit_exe.redirect == "{experiment_run_dir}/edit.out"
    assert edit_exe.output_capture == OUTPUT_CAPTURE.STDERR

    patch_exe = app.executables[frozenset(["+enable_patch"])]["patch_cfg"]
    assert patch_exe.when == ["+enable_patch"]
    assert patch_exe.redirect == "{experiment_run_dir}/patch.out"
    assert patch_exe.output_capture == OUTPUT_CAPTURE.STDOUT


def test_env_var_modification_exposes_separator():
    """env_var_modification explicitly exposes separator and forwards it."""
    sig = inspect.signature(mod_lang.env_var_modification)
    assert "separator" in sig.parameters
    assert sig.parameters["separator"].kind == inspect.Parameter.KEYWORD_ONLY
    assert sig.parameters["separator"].default == ":"

    class MockMod(metaclass=DirectiveMeta):
        name = "mock_sep_mod"
        origin_type = "modifier"
        __module__ = "ramble.mod"
        _language_types = ("shared", "modifier")

        mod_lang.mode("standard", description="Standard mode")
        mod_lang.env_var_modification(
            "MY_FLAGS",
            modification="-O3",
            method="append",
            mode="standard",
            separator=" ",
        )

    mod = MockMod()
    when_key = frozenset(["mock_sep_mod_mode=standard"])
    ev_mod = mod.env_var_modifications[when_key]["MY_FLAGS"]
    assert ev_mod.append == [{"vars": {"MY_FLAGS": "-O3"}, "var-separator": " "}]


@pytest.mark.parametrize(
    "directive_fn",
    [
        mod_lang.modifier_variable,
        pm_lang.package_manager_variable,
        wm_lang.workflow_manager_variable,
    ],
)
def test_object_variable_wrappers_expose_shared_kwargs(directive_fn):
    """Object-specific variable wrappers explicitly expose strict, env var, and scoped args."""
    sig = inspect.signature(directive_fn)
    for param_name in ("strict", "environment_variable_name", "scoped"):
        assert param_name in sig.parameters
        assert sig.parameters[param_name].kind == inspect.Parameter.KEYWORD_ONLY


def test_variable_hides_error_context_and_preserves_kwarg_compat():
    """shared_language.variable omits internal error_context from signature without breaking."""
    sig = inspect.signature(shared_lang.variable)
    assert "error_context" not in sig.parameters
    assert "environment_variable_name" in sig.parameters
    assert "scoped" in sig.parameters

    class MockObj(metaclass=DirectiveMeta):
        name = "mock_var_obj"
        origin_type = "modifier"
        __module__ = "ramble.mod"
        _language_types = ("shared", "modifier")

        shared_lang.variable(
            "scoped_var",
            default="val",
            description="Scoped variable",
            values=["val", "other"],
            strict=False,
            environment_variable_name="SCOPED_ENV",
            scoped=True,
            error_context="legacy_context",
        )

    obj = MockObj()
    var = obj.object_variables[frozenset()][0]
    assert var.name == "modifier::mock_var_obj::scoped_var"
    assert obj.validators == {}
    env_var = obj.object_environment_variables[frozenset()][0]
    assert env_var.name == "SCOPED_ENV"
    assert env_var.value == "{modifier::mock_var_obj::scoped_var}"


def test_wrapper_variable_directives_forward_explicit_kwargs():
    """modifier_variable, package_manager_variable, and workflow_manager_variable forward args."""

    class MockMod(metaclass=DirectiveMeta):
        name = "mock_mod"
        origin_type = "modifier"
        __module__ = "ramble.mod"
        _language_types = ("shared", "modifier")

        mod_lang.mode("standard", description="Standard mode")
        mod_lang.modifier_variable(
            "opt",
            default="a",
            description="Option",
            values=["a", "b"],
            mode="standard",
            strict=False,
            environment_variable_name="MOD_OPT",
            scoped=True,
        )

    mod = MockMod()
    when_key = frozenset(["mock_mod_mode=standard"])
    assert mod.object_variables[when_key][0].name == "modifier::mock_mod::opt"
    assert mod.validators == {}
    assert mod.object_environment_variables[when_key][0].name == "MOD_OPT"

    class MockPM(metaclass=DirectiveMeta):
        name = "mock_pm"
        origin_type = "package_manager"
        __module__ = "ramble.pkg_man"
        _language_types = ("shared", "package_manager")

        pm_lang.package_manager_variable(
            "pm_opt",
            default="x",
            description="PM option",
            values=["x", "y"],
            strict=True,
            environment_variable_name="PM_OPT",
            scoped=True,
        )

    pm = MockPM()
    assert pm.object_variables[frozenset()][0].name == "package_manager::mock_pm::pm_opt"
    assert frozenset() in pm.validators
    assert pm.object_environment_variables[frozenset()][0].name == "PM_OPT"

    class MockWM(metaclass=DirectiveMeta):
        name = "mock_wm"
        origin_type = "workflow_manager"
        __module__ = "ramble.wm"
        _language_types = ("shared", "workflow_manager")

        wm_lang.workflow_manager_variable(
            "wm_opt",
            default="z",
            description="WM option",
            values=["z"],
            strict=False,
            environment_variable_name="WM_OPT",
            scoped=True,
        )

    wm = MockWM()
    assert wm.object_variables[frozenset()][0].name == "workflow_manager::mock_wm::wm_opt"
    assert wm.validators == {}
    assert wm.object_environment_variables[frozenset()][0].name == "WM_OPT"
