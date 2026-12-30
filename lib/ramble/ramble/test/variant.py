# Copyright 2022-2026 The Ramble Authors
#
# Licensed under the Apache License, Version 2.0 <LICENSE-APACHE or
# https://www.apache.org/licenses/LICENSE-2.0> or the MIT license
# <LICENSE-MIT or https://opensource.org/licenses/MIT>, at your
# option. This file may not be copied, modified, or distributed
# except according to those terms.

import os

import pytest

import ramble.variants
import ramble.workspace
from ramble.main import RambleCommand
from ramble.util.format import when_order

pytestmark = pytest.mark.usefixtures(
    "mutable_config",
    "mutable_mock_workspace_path",
    "mutable_mock_apps_repo",
    "mock_modifiers",
    "mock_base_applications",
)

config = RambleCommand("config")
workspace = RambleCommand("workspace")
on = RambleCommand("on")


def test_default_arg_works(request):
    ws_name = request.node.name

    global_args = ["-w", ws_name]

    with ramble.workspace.create(ws_name) as ws:
        workspace(
            "manage",
            "experiments",
            "when-variants",
            "--wf",
            "test_wl",
            "-v",
            "n_ranks=1",
            "-v",
            "n_nodes=1",
            "-v",
            "processes_per_node=1",
            "-V",
            "package_manager=spack",
            "--default-variable-value",
            "1",
            global_args=global_args,
        )

        ws._re_read()
        workspace("concretize", global_args=global_args)
        workspace("setup", "--dry-run", global_args=global_args)

        with open(ws.config_file_path, encoding="utf-8") as f:
            data = f.read()

            assert "zlib@1.2.11" not in data
            assert "zlib@1.2.12" in data

        script_path = os.path.join(
            ws.experiment_dir, "when-variants", "test_wl", "generated", "execute_experiment"
        )

        with open(script_path, encoding="utf-8") as f:
            data = f.read()

            assert "echo 'Test'" in data


def test_default_variant_value_works_with_when(request):
    ws_name = request.node.name

    global_args = ["-w", ws_name]

    with ramble.workspace.create(ws_name) as ws:
        workspace(
            "manage",
            "experiments",
            "when-variants",
            "--wf",
            "test_wl",
            "-v",
            "n_ranks=1",
            "-v",
            "n_nodes=1",
            "-v",
            "processes_per_node=1",
            "-V",
            "package_manager=spack",
            "--default-variable-value",
            "1",
            global_args=global_args,
        )

        ws._re_read()
        workspace("concretize", global_args=global_args)

        with open(ws.config_file_path, encoding="utf-8") as f:
            data = f.read()

            assert "zlib@1.2.11" not in data
            assert "zlib@1.2.12" in data


def test_changed_variant_value_works_with_when(request):
    ws_name = request.node.name

    global_args = ["-w", ws_name]

    with ramble.workspace.create(ws_name) as ws:
        workspace(
            "manage",
            "experiments",
            "when-variants",
            "--wf",
            "test_wl",
            "-v",
            "n_ranks=1",
            "-v",
            "n_nodes=1",
            "-v",
            "processes_per_node=1",
            "-V",
            "package_manager=spack",
            "--default-variable-value",
            "1",
            global_args=global_args,
        )

        config("add", "variants:zlib_type:testing", global_args=global_args)

        ws._re_read()
        workspace("concretize", global_args=global_args)

        with open(ws.config_file_path, encoding="utf-8") as f:
            data = f.read()

            assert "zlib@1.2.11" in data
            assert "zlib@1.2.12" not in data


def test_invalid_variant_value_errors(request):
    ws_name = request.node.name

    global_args = ["-w", ws_name]

    with ramble.workspace.create(ws_name) as ws:
        workspace(
            "manage",
            "experiments",
            "when-variants",
            "--wf",
            "test_wl",
            "-v",
            "n_ranks=1",
            "-v",
            "n_nodes=1",
            "-v",
            "processes_per_node=1",
            "-V",
            "package_manager=spack",
            "--default-variable-value",
            "1",
            global_args=global_args,
        )

        config("add", "variants:zlib_type:invalid", global_args=global_args)

        ws._re_read()

        with pytest.raises(ramble.variants.RambleVariantError):
            workspace("concretize", global_args=global_args)


def test_boolean_variants(request):
    ws_name = request.node.name

    global_args = ["-w", ws_name]

    with ramble.workspace.create(ws_name) as ws:
        workspace(
            "manage",
            "experiments",
            "when-variants",
            "--wf",
            "test_wl",
            "-v",
            "n_ranks=1",
            "-v",
            "n_nodes=1",
            "-v",
            "processes_per_node=1",
            "-V",
            "package_manager=spack",
            "--default-variable-value",
            "1",
            global_args=global_args,
        )

        config("add", "variants:inc_zlib:false", global_args=global_args)

        ws._re_read()
        workspace("concretize", global_args=global_args)

        with open(ws.config_file_path, encoding="utf-8") as f:
            data = f.read()

            assert "zlib@1.2.11" not in data
            assert "zlib@1.2.12" not in data


def test_non_matched_variants_are_ignored(request):
    ws_name = request.node.name

    global_args = ["-w", ws_name]

    with ramble.workspace.create(ws_name) as ws:
        workspace(
            "manage",
            "experiments",
            "when-variants",
            "--wf",
            "test_wl",
            "-v",
            "n_ranks=1",
            "-v",
            "n_nodes=1",
            "-v",
            "processes_per_node=1",
            "-V",
            "package_manager=pip",
            "--default-variable-value",
            "1",
            global_args=global_args,
        )

        ws._re_read()
        workspace("concretize", global_args=global_args)

        with open(ws.config_file_path, encoding="utf-8") as f:
            data = f.read()

            assert "zlib" not in data


@pytest.mark.parametrize(
    "test_name,mode,expected_spec",
    [
        ("when_modifier", "test", "zlib@1.2.13"),
        ("when_modifier_mode", "exp-scope", "mod_mode_pkg@2.1"),
    ],
)
def test_modifier_variants_works_with_when(
    test_name,
    mode,
    expected_spec,
    mutable_mock_workspace_path,
    mutable_mock_apps_repo,
    mock_modifiers,
):
    workspace_name = test_name
    global_args = ["-w", workspace_name]

    with ramble.workspace.create(workspace_name) as ws:
        workspace(
            "manage",
            "experiments",
            "when-variants",
            "--wf",
            "test_wl",
            "-e",
            "test",
            "-v",
            "n_ranks=1",
            "-v",
            "n_nodes=1",
            "-v",
            "processes_per_node=1",
            "-V",
            "package_manager=spack",
            "--default-variable-value",
            "1",
            global_args=global_args,
        )
        workspace(
            "manage", "modifiers", "--add", "-n", "test-mod", "-m", mode, global_args=global_args
        )
        config("add", "variants:zlib_type:modifier", global_args=global_args)
        config("add", "variants:inc_zlib:true", global_args=global_args)

        ws._re_read()
        workspace("concretize", "-f", global_args=global_args)

        with open(ws.config_file_path, encoding="utf-8") as f:
            data = f.read()
            assert expected_spec in data


def test_variant_info_works(request):
    ws_name = request.node.name

    global_args = ["-w", ws_name]

    with ramble.workspace.create(ws_name) as ws:
        workspace(
            "manage",
            "experiments",
            "when-variants",
            "--wf",
            "test_wl",
            "-v",
            "n_ranks=1",
            "-v",
            "n_nodes=1",
            "-v",
            "processes_per_node=1",
            "-V",
            "package_manager=spack",
            "--default-variable-value",
            "1",
            global_args=global_args,
        )

        ws._re_read()
        workspace("concretize", global_args=global_args)
        info_out = workspace("info", "--variants", global_args=global_args)

        assert "application_name=when-variants" in info_out
        assert "indirect_variant=test-value" in info_out


@pytest.mark.parametrize("test_value", ["value1", "value2", "value3"])
def test_variant_nesting_works(workspace_name, test_value):
    global_args = ["-w", workspace_name]

    with ramble.workspace.create(workspace_name) as ws:
        ws.write()

        with open(os.path.join(ws.config_dir, "variants.yaml"), "w+", encoding="utf-8") as f:
            f.write(f"""variants:
  iterative_variant: {test_value}
  iterative_variant2: {test_value}""")
        workspace(
            "manage",
            "experiments",
            "when-variants",
            "--wf",
            "test_wl",
            "-v",
            "n_ranks=1",
            "-v",
            "n_nodes=1",
            "-v",
            "processes_per_node=1",
            "-V",
            "package_manager=spack",
            "--default-variable-value",
            "1",
            global_args=global_args,
        )

        ws._re_read()
        exec_out = on("--executor='echo {leaf_value}'", global_args=global_args)

        assert test_value in exec_out


@pytest.mark.parametrize(
    "variant_scope,expected_bool,expected_val",
    [
        ("pkg_args", True, "one"),
        ("pkg_args", False, "two"),
        ("mod_pkg_args", True, "one"),
        ("mod_pkg_args", False, "two"),
    ],
)
def test_variant_expansion(workspace_name, variant_scope, expected_bool, expected_val):
    global_args = ["-w", workspace_name]

    app_env_name = "when-variants-{application::variant::bool}-{application::variant::val}"
    mod_env_name = "mod_package_with_args-{modifier::variant::bool}-{modifier::variant::val}"

    with ramble.workspace.create(workspace_name) as ws:
        workspace(
            "manage",
            "experiments",
            "when-variants@1.0",
            "--wf",
            "test_wl",
            "-e",
            "generated",
            "-v",
            "n_ranks=1",
            "-v",
            "n_nodes=1",
            "-v",
            "processes_per_node=1",
            "-V",
            "package_manager=spack",
            global_args=global_args,
        )

        config("add", f"variants:{variant_scope}:true", global_args=global_args)
        config("add", f"variants:bool:{expected_bool}", global_args=global_args)
        config("add", f"variants:val:{expected_val}", global_args=global_args)

        if variant_scope == "mod_pkg_args":
            workspace(
                "manage", "modifiers", "--add", "--name", "spack-mod", global_args=global_args
            )

        ws._re_read()
        workspace("concretize", global_args=global_args)

        with open(ws.config_file_path, encoding="utf-8") as f:
            data = f.read()

            if variant_scope == "pkg_args":
                assert f"{app_env_name}:" in data
            elif variant_scope == "mod_pkg_args":
                assert f"{mod_env_name}:" in data

        b_spec = "+bool" if expected_bool else "~bool"
        v_spec = f"val={expected_val}"
        if variant_scope == "pkg_args":
            spack_spec = "when-variants@1.0 " + b_spec + " " + v_spec
        elif variant_scope == "mod_pkg_args":
            spack_spec = "mod_package@1.1 " + b_spec + " " + v_spec

        captured = workspace("info", "-v", global_args=global_args)

        assert spack_spec in captured


def test_repeat_variants_in_analyze(request):
    ws_name = request.node.name

    global_args = ["-w", ws_name]

    with ramble.workspace.create(ws_name) as ws:
        workspace(
            "manage",
            "experiments",
            "when-variants",
            "--wf",
            "test_wl",
            "-v",
            "n_ranks=1",
            "-v",
            "n_nodes=1",
            "-v",
            "processes_per_node=1",
            "-V",
            "package_manager=spack",
            "--default-variable-value",
            "1",
            global_args=global_args,
        )

        ws._re_read()
        workspace("concretize", global_args=global_args)
        workspace("setup", "--dry-run", global_args=global_args)
        workspace("analyze", global_args=global_args)

        with open(os.path.join(ws.root, "results.latest.txt"), encoding="utf-8") as f:
            data = f.read()

            assert "is_repeat_parent" in data
            assert "is_repeat_child" in data
            assert "repeat_index" in data


@pytest.mark.parametrize(
    "var_value,should_fail",
    [
        (None, False),
        ("valid_val", False),
        ("invalid_val", True),
    ],
)
def test_templated_variant_validation(workspace_name, var_value, should_fail):
    ws_name = workspace_name
    global_args = ["-w", ws_name]

    with ramble.workspace.create(ws_name) as ws:
        workspace(
            "manage",
            "experiments",
            "when-variants",
            "--wf",
            "test_wl",
            "-v",
            "n_ranks=1",
            "-v",
            "n_nodes=1",
            "-v",
            "processes_per_node=1",
            "-V",
            "package_manager=spack",
            "--default-variable-value",
            "1",
            global_args=global_args,
        )

        config(
            "add",
            "variants:templated_validation:'{templated_validation_var}'",
            global_args=global_args,
        )

        if var_value is not None:
            config(
                "add",
                f"variables:templated_validation_var:{var_value}",
                global_args=global_args,
            )

        ws._re_read()

        if should_fail:
            with pytest.raises(ramble.variants.RambleVariantError):
                workspace("concretize", global_args=global_args)
        else:
            workspace("concretize", global_args=global_args)


def test_variant_set_callable_validation():
    v_set = ramble.variants.VariantSet()

    def my_validator(val):
        return val in [1, 3, 5]

    v_set.default_variant("my_var", default=1, description="odd numbers", values=my_validator)

    # Check that it validates valid values
    v_set.experiment_variant("my_var", 3)
    defs = v_set.as_set()
    assert "my_var=3" in defs

    # Check invalid value raises error
    v_set2 = ramble.variants.VariantSet()
    v_set2.default_variant("my_var", default=1, description="odd numbers", values=my_validator)
    v_set2.experiment_variant("my_var", 2)

    with pytest.raises(ramble.variants.RambleVariantError):
        v_set2.as_set()


def test_variant_set_conditional_invalidation():
    """Test that the variant set cache is invalidated only when modified."""
    v_set = ramble.variants.VariantSet()
    v_set.default_variant("my_var", default=1)
    v_set.as_set()
    assert v_set._set_cache is not None

    v_set.default_variant("my_var", default=1)
    assert v_set._set_cache is not None

    v_set.default_variant("my_var", default=2)
    assert v_set._set_cache is None

    v_set.as_set()
    assert v_set._set_cache is not None

    v_set2 = ramble.variants.VariantSet()
    v_set2.default_variant("my_var", default=2)

    v_set.merge_default_variants(v_set2)
    assert v_set._set_cache is not None

    v_set3 = ramble.variants.VariantSet()
    v_set3.default_variant("other_var", default=3)

    v_set.merge_default_variants(v_set3)
    assert v_set._set_cache is None


@pytest.mark.parametrize(
    "mutate,expected",
    [
        pytest.param(
            lambda vs: vs.default_variant("var_b", default="b"),
            "var_b=b",
            id="default",
        ),
        pytest.param(
            lambda vs: vs.experiment_variant("var_c", "c1"),
            "var_c=c1",
            id="experiment",
        ),
        pytest.param(
            lambda vs: vs.multi_value_variant("tag", "t1"),
            "tag=t1",
            id="multi_value",
        ),
        pytest.param(
            lambda vs: vs.version_variant("app_version", "1.0"),
            "app_version=1.0",
            id="version",
        ),
    ],
)
def test_variant_set_merge_variants_invalidation_by_bucket(mutate, expected):
    """Test merge_variants preserves cache on no-op and invalidates on any bucket mutation."""
    base = ramble.variants.VariantSet()
    base.default_variant("var_a", default="a")
    base.experiment_variant("var_a", "a_override")
    base.default_variant("var_c", default="c0")
    base.as_set()
    assert base._set_cache is not None

    # No-op merge with already-present keys preserves the cache
    same = ramble.variants.VariantSet()
    same.default_variant("var_a", default="a_other")
    same.experiment_variant("var_a", "a_other_override")
    base.merge_variants(same)
    assert base._set_cache is not None

    extra = ramble.variants.VariantSet()
    mutate(extra)
    base.merge_variants(extra)
    assert base._set_cache is None
    assert expected in base.as_set()


def test_variant_set_merge_variants_merges_all_buckets():
    """Test merge_variants merges all four buckets without short-circuiting or aliasing."""
    base = ramble.variants.VariantSet()
    base.default_variant("var_c", default="c0")
    base.as_set()

    extra = ramble.variants.VariantSet()
    extra.default_variant("var_b", default="b")
    extra.experiment_variant("var_c", "c1")
    extra.multi_value_variant("tag", "t1")
    extra.version_variant("app_version", "1.0")

    base.merge_variants(extra)
    assert base._set_cache is None
    assert {"var_b=b", "var_c=c1", "tag=t1", "app_version=1.0"}.issubset(base.as_set())

    # Mutating merged multi-value variants must not alias the source set
    base.multi_value_variant("tag", "t2")
    assert "tag=t2" not in extra.as_set()


def test_variant_cache_invalidation_propagates_to_child_objects(request):
    """Test variant cache invalidation updates modifier modded_variables and child objects."""
    ws_name = request.node.name
    global_args = ["-w", ws_name]

    with ramble.workspace.create(ws_name) as ws:
        workspace(
            "manage",
            "experiments",
            "when-variants",
            "--wf",
            "test_wl",
            "-e",
            "test",
            "-v",
            "n_ranks=1",
            "-v",
            "n_nodes=1",
            "-v",
            "processes_per_node=1",
            "-V",
            "package_manager=spack",
            "--default-variable-value",
            "1",
            global_args=global_args,
        )
        workspace(
            "manage",
            "modifiers",
            "--add",
            "-n",
            "when-modifier",
            "-m",
            "test",
            global_args=global_args,
        )

        exp_set = ws.build_experiment_set()
        assert exp_set.num_experiments() == 1
        for _, app, _ in exp_set.all_experiments():
            assert app._modifier_instances
            mod = app._modifier_instances[0]
            pkg_man = app.package_manager

            # Populate cached variant sets on app, modifier, and package manager
            assert app.experiment_variants().value("inc_zlib") is True
            assert pkg_man.experiment_variants().value("inc_zlib") is True
            assert mod.modded_variables(app) == {}

            # Mutate app variants and clear via app.clear_variant_cache();
            # child objects must observe the updated variants instead of stale caches
            app.object_variants.experiment_variant("variable_modification_active", True)
            app.object_variants.experiment_variant("inc_zlib", False)
            app.clear_variant_cache()

            assert pkg_man.experiment_variants().value("inc_zlib") is False
            assert mod.modded_variables(app) == {"test_variable": "test var modified"}

            # Changing modifier mode via set_modifier_variants() must invalidate the modifier cache
            mod._usage_mode = "standard"
            mod.object_variants.multi_value_variants.pop(f"{mod.name}_mode", None)
            mod.set_modifier_variants()
            assert mod.modded_variables(app) == {}


def test_workload_group_variant(workspace_name):
    global_args = ["-w", workspace_name]

    with ramble.workspace.create(workspace_name):
        workspace(
            "manage",
            "experiments",
            "when-directives",
            "--wf",
            "test_wl",
            "-v",
            "n_ranks=1",
            "-v",
            "n_nodes=1",
            "-v",
            "processes_per_node=1",
            "-V",
            "package_manager=spack",
            "--default-variable-value",
            "1",
            global_args=global_args,
        )

        info_out = workspace("info", "--variants", global_args=global_args)

        assert "workload_group=test_wl_group" in info_out
        assert "workload_group=all_workloads" in info_out


def test_boolean_variant_output_formatting():
    v_set = ramble.variants.VariantSet()
    v_set.default_variant("bool_var", default=True, values=[True, False])
    v_set.default_variant("false_var", default=False, values=[True, False])
    v_set.default_variant("str_var", default="foo")

    # Evaluation set contains all condition forms for when clause matching
    eval_set = v_set.as_set()
    assert "+bool_var" in eval_set
    assert "bool_var=True" in eval_set
    assert "bool_var=true" in eval_set
    assert "~false_var" in eval_set
    assert "false_var=False" in eval_set
    assert "false_var=false" in eval_set

    # Output set contains only + or ~ format for booleans
    output_set = v_set.as_set(for_output=True)
    assert "+bool_var" in output_set
    assert "bool_var=True" not in output_set
    assert "bool_var=true" not in output_set
    assert "~false_var" in output_set
    assert "false_var=False" not in output_set
    assert "false_var=false" not in output_set
    assert "str_var=foo" in output_set

    sorted_output = sorted(output_set, key=when_order)
    assert sorted_output == ["str_var=foo", "+bool_var", "~false_var"]


def test_containerized_reserved_variant(request):
    ws_name = request.node.name
    global_args = ["-w", ws_name]

    with ramble.workspace.create(ws_name) as ws:
        workspace(
            "manage",
            "experiments",
            "when-variants",
            "--wf",
            "test_wl",
            "-v",
            "n_ranks=1",
            "-v",
            "n_nodes=1",
            "-v",
            "processes_per_node=1",
            "-V",
            "package_manager=spack",
            "--default-variable-value",
            "1",
            global_args=global_args,
        )

        ws._re_read()

        # Verify it validates correctly without errors
        workspace("concretize", global_args=global_args)

        # Verify reserved variants raise an error, while standard variants are permitted
        with pytest.raises(ramble.variants.RambleVariantError):
            ramble.variants.validate_variant("workflow_manager")

        assert "containerized" in ramble.variants.standard_variants
        ramble.variants.validate_variant("containerized")
        ramble.variants.validate_variant("containerized", default=True, values=(True, False))

        with pytest.raises(ramble.variants.RambleVariantError):
            ramble.variants.validate_variant("containerized", values=["invalid_value"])

        # Verify that containerized is false by default in workspace config context
        # (It should load from etc/ramble/defaults/variants.yaml)
        exp_set = ws.build_experiment_set()
        for _, app, _ in exp_set.all_experiments():
            assert not app.object_variants.value("containerized")
            assert not app.experiment_variants().value("containerized")

        # Set it to true in workspace config and verify
        config("add", "variants:containerized:true", global_args=global_args)
        ws._re_read()
        exp_set = ws.build_experiment_set()
        for _, app, _ in exp_set.all_experiments():
            assert app.object_variants.value("containerized")
            assert app.experiment_variants().value("containerized")


def test_workflow_manager_containerized_propagation(request):
    ws_name = request.node.name
    global_args = ["-w", ws_name]

    with ramble.workspace.create(ws_name) as ws:
        workspace(
            "manage",
            "experiments",
            "when-variants",
            "--wf",
            "test_wl",
            "-v",
            "n_ranks=1",
            "-v",
            "n_nodes=1",
            "-v",
            "processes_per_node=1",
            "-V",
            "package_manager=spack",
            "--default-variable-value",
            "1",
            global_args=global_args,
        )

        # Define mpi_command variable to satisfy keyword validation
        config("add", "variables:mpi_command:mpirun -n {n_ranks}", global_args=global_args)

        # Set workflow manager to gke-mpi (containerized)
        config("add", "variants:workflow_manager:gke-mpi", global_args=global_args)
        ws._re_read()

        # Verify it defaults to containerized=True
        exp_set = ws.build_experiment_set()
        for _, app, _ in exp_set.all_experiments():
            assert app.experiment_variants().value("containerized")

        # Now set it explicitly to false, and verify it respects the user override
        config("add", "variants:containerized:false", global_args=global_args)
        ws._re_read()
        exp_set = ws.build_experiment_set()
        for _, app, _ in exp_set.all_experiments():
            assert not app.experiment_variants().value("containerized")


def test_modifier_containerized_propagation(request, mock_modifiers, mock_base_modifiers):
    mock_modifiers.put_first(
        ramble.repository.Repo(ramble.paths.builtin_path, ramble.repository.ObjectTypes.modifiers)
    )
    mock_base_modifiers.put_first(
        ramble.repository.Repo(
            ramble.paths.builtin_path, ramble.repository.ObjectTypes.base_modifiers
        )
    )
    ws_name = request.node.name
    global_args = ["-w", ws_name]

    with ramble.workspace.create(ws_name) as ws:
        workspace(
            "manage",
            "experiments",
            "when-variants",
            "--wf",
            "test_wl",
            "-v",
            "n_ranks=1",
            "-v",
            "n_nodes=1",
            "-v",
            "processes_per_node=1",
            "-V",
            "package_manager=spack",
            "--default-variable-value",
            "1",
            global_args=global_args,
        )

        # Define mpi_command and container_uri variables
        config("add", "variables:mpi_command:mpirun -n {n_ranks}", global_args=global_args)
        config("add", "variables:container_uri:fake-uri", global_args=global_args)

        # By default, user-managed workflow manager without container
        # modifier has containerized=False
        exp_set = ws.build_experiment_set()
        for _, app, _ in exp_set.all_experiments():
            assert not app.experiment_variants().value("containerized")
            assert "container_only_var" not in app.variables

        # Add docker modifier (inherits containerized=True from container-base)
        workspace(
            "manage",
            "modifiers",
            "--add",
            "-s",
            "workspace",
            "-n",
            "docker",
            global_args=global_args,
        )
        ws._re_read()

        exp_set = ws.build_experiment_set()
        for _, app, _ in exp_set.all_experiments():
            assert app.experiment_variants().value("containerized")
            assert "container_only_var" in app.variables

        # Explicit user override variants:containerized:false takes precedence
        config("add", "variants:containerized:false", global_args=global_args)
        ws._re_read()

        exp_set = ws.build_experiment_set()
        for _, app, _ in exp_set.all_experiments():
            assert not app.experiment_variants().value("containerized")
            assert "container_only_var" not in app.variables


def test_containerized_app_variable_guarding(request):
    ws_name = request.node.name
    global_args = ["-w", ws_name]

    with ramble.workspace.create(ws_name) as ws:
        workspace(
            "manage",
            "experiments",
            "when-variants",
            "--wf",
            "test_wl",
            "-v",
            "n_ranks=1",
            "-v",
            "n_nodes=1",
            "-v",
            "processes_per_node=1",
            "-V",
            "package_manager=spack",
            "--default-variable-value",
            "1",
            global_args=global_args,
        )

        # Define mpi_command variable to satisfy keyword validation
        config("add", "variables:mpi_command:mpirun -n {n_ranks}", global_args=global_args)

        # By default, workflow manager is user-managed, so containerized=False.
        # Verify container_only_var is NOT defined as a workload variable.
        ws._re_read()
        exp_set = ws.build_experiment_set()
        for _, app, _ in exp_set.all_experiments():
            assert "container_only_var" not in app.variables

        # Switch to a containerized workflow manager (gke-mpi)
        config("add", "variants:workflow_manager:gke-mpi", global_args=global_args)
        ws._re_read()
        exp_set = ws.build_experiment_set()
        for _, app, _ in exp_set.all_experiments():
            assert "container_only_var" in app.variables

        # Switch back to user-managed workflow manager but explicitly set containerized: true
        config("add", "variants:workflow_manager:user-managed", global_args=global_args)
        config("add", "variants:containerized:true", global_args=global_args)
        ws._re_read()
        exp_set = ws.build_experiment_set()
        for _, app, _ in exp_set.all_experiments():
            assert "container_only_var" in app.variables
