# Copyright 2022-2026 The Ramble Authors
#
# Licensed under the Apache License, Version 2.0 <LICENSE-APACHE or
# https://www.apache.org/licenses/LICENSE-2.0> or the MIT license
# <LICENSE-MIT or https://opensource.org/licenses/MIT>, at your
# option. This file may not be copied, modified, or distributed
# except according to those terms.

import warnings

import deprecation
import pytest
from packaging import version as pkg_version

import ramble
import ramble.language.application_language as app_lang
import ramble.language.platform_language as plat_lang
import ramble.language.shared_language as shared_lang
import ramble.util.deprecations as deprecations_mod
from ramble.error import DirectiveError
from ramble.language.language_base import DeprecatedArg, DirectiveMeta
from ramble.util.deprecations import DeprecatedArg as UtilDeprecatedArg
from ramble.util.deprecations import deprecation_warning_context
from ramble.util.logger import logger


@pytest.fixture(autouse=True)
def isolate_directive_registry():
    """Snapshot and restore DirectiveMeta global registries around each test."""
    import ramble.language.modifier_language  # noqa: F401
    import ramble.language.package_manager_language  # noqa: F401
    import ramble.language.system_language  # noqa: F401
    import ramble.language.utility_language  # noqa: F401
    import ramble.language.workflow_manager_language  # noqa: F401

    saved_dict_names = set(DirectiveMeta._directive_dict_names)
    saved_init_values = dict(DirectiveMeta._directive_init_values)
    saved_to_dicts = dict(DirectiveMeta._directive_to_dicts)
    saved_dict_to_dirs = {k: list(v) for k, v in DirectiveMeta._dict_to_directives.items()}
    saved_functions = dict(DirectiveMeta._directive_functions)
    saved_arg_specs = dict(DirectiveMeta._directive_arg_specs)
    saved_types = dict(DirectiveMeta._directive_types)
    saved_type_scoped = {k: set(v) for k, v in DirectiveMeta._type_scoped_dicts.items()}
    saved_shared = set(DirectiveMeta._shared_dict_names)
    saved_descriptor_cache = dict(DirectiveMeta._descriptor_cache)

    yield

    DirectiveMeta._directive_dict_names.clear()
    DirectiveMeta._directive_dict_names.update(saved_dict_names)
    DirectiveMeta._directive_init_values.clear()
    DirectiveMeta._directive_init_values.update(saved_init_values)
    DirectiveMeta._directive_to_dicts.clear()
    DirectiveMeta._directive_to_dicts.update(saved_to_dicts)
    DirectiveMeta._dict_to_directives.clear()
    for k, v in saved_dict_to_dirs.items():
        DirectiveMeta._dict_to_directives[k] = v
    DirectiveMeta._directive_functions.clear()
    DirectiveMeta._directive_functions.update(saved_functions)
    DirectiveMeta._directive_arg_specs.clear()
    DirectiveMeta._directive_arg_specs.update(saved_arg_specs)
    DirectiveMeta._directive_types.clear()
    DirectiveMeta._directive_types.update(saved_types)
    DirectiveMeta._type_scoped_dicts.clear()
    for k, v in saved_type_scoped.items():
        DirectiveMeta._type_scoped_dicts[k] = v
    DirectiveMeta._shared_dict_names.clear()
    DirectiveMeta._shared_dict_names.update(saved_shared)
    DirectiveMeta._descriptor_cache.clear()
    DirectiveMeta._descriptor_cache.update(saved_descriptor_cache)
    DirectiveMeta._execution_plan_cache.clear()


def test_default_args_filters_unsupported_keys_for_closed_directives(monkeypatch):
    """default_args injects only accepted kwargs for closed directives without warning."""
    logged_warnings = []
    monkeypatch.setattr(logger, "warn", lambda msg, *a, **kw: logged_warnings.append(msg))

    @DirectiveMeta.directive(dicts="strict_items")
    def strict_directive(name, target="default_target"):
        def _exec(obj):
            obj.strict_items[name] = target

        return _exec

    @DirectiveMeta.directive(dicts="loose_items")
    def closed_var_kw_directive(name, target="default_target", **kwargs):
        def _exec(obj):
            obj.loose_items[name] = (target, dict(kwargs))

        return _exec

    class FilteredDefaultArgsApp(metaclass=app_lang.ApplicationMeta):
        name = "filtered_default_args_app"
        origin_type = "application"
        __module__ = "ramble.app"
        _language_types = ("shared", "application")

        app_lang.workload("wl1", executables=["exe1"])
        with shared_lang.default_args(
            workload="wl1", target="from_default", unrelated_key="ignored"
        ):
            strict_directive("s1")
            closed_var_kw_directive("l1")
            app_lang.workload_variable("v1", default="1", description="var 1")
            shared_lang.figure_of_merit("f1", r"val=(\d+)", "1", log_file="out.log")

    assert FilteredDefaultArgsApp.strict_items == {"s1": "from_default"}
    assert FilteredDefaultArgsApp.loose_items == {"l1": ("from_default", {})}
    wl_vars = FilteredDefaultArgsApp.workloads[frozenset()]["wl1"].variables[frozenset()]
    assert [v.name for v in wl_vars] == ["v1"]
    assert "f1" in FilteredDefaultArgsApp.figures_of_merit[frozenset()][frozenset()]
    assert logged_warnings == []


def test_default_args_nested_and_explicit_overrides():
    """Nested default_args, explicit kwargs, and positional args override outer defaults."""

    @DirectiveMeta.directive(dicts="recorded_items")
    def record_item(name, target="base", mode="normal"):
        def _exec(obj):
            obj.recorded_items[name] = (target, mode)

        return _exec

    class OverrideApp(metaclass=DirectiveMeta):
        name = "override_app"
        __module__ = "ramble.app"

        with shared_lang.default_args(target="outer_target", mode="outer_mode"):
            record_item("from_outer")
            with shared_lang.default_args(target="inner_target"):
                record_item("from_inner")
                record_item("kw_override", target="explicit_kw")
                record_item("pos_override", "explicit_pos")

    assert OverrideApp.recorded_items == {
        "from_outer": ("outer_target", "outer_mode"),
        "from_inner": ("inner_target", "outer_mode"),
        "kw_override": ("explicit_kw", "outer_mode"),
        "pos_override": ("explicit_pos", "outer_mode"),
    }


def test_open_kwargs_directives_accept_extra_kwargs_without_warning(monkeypatch):
    """Open-ended directives allow arbitrary extra kwargs without warning."""
    logged_warnings = []
    monkeypatch.setattr(logger, "warn", lambda msg, *a, **kw: logged_warnings.append(msg))

    for directive_name in ("input_file", "requires_utility", "modifier", "variant"):
        assert DirectiveMeta._directive_arg_specs[directive_name].allow_extra_kwargs is True

    class OpenKwargsApp(metaclass=app_lang.ApplicationMeta):
        name = "open_kwargs_app"
        origin_type = "application"
        __module__ = "ramble.app"
        _language_types = ("shared", "application")

        with shared_lang.default_args(branch="main"):
            app_lang.input_file(
                "in1",
                url="https://example.com/repo.git",
                description="Git input",
                md5="badb100d1989",
            )
        shared_lang.requires_utility("spack", min_version="0.22.0")
        shared_lang.modifier("my-mod", custom_opt="enabled")
        shared_lang.variant("opt", default=True, description="Opt", extra_meta="abc")

    in_dict = OpenKwargsApp.inputs[frozenset()]["in1"]
    assert in_dict["branch"] == "main"
    assert in_dict["md5"] == "badb100d1989"
    assert OpenKwargsApp.required_utilities[frozenset()]["spack"]["min_version"] == "0.22.0"
    assert OpenKwargsApp.object_modifiers[frozenset()][0]["custom_opt"] == "enabled"
    assert OpenKwargsApp.class_variants["opt"]["extra_meta"] == "abc"
    assert logged_warnings == []


def test_unknown_explicit_kwargs_warn_on_closed_directives(monkeypatch):
    """Unrecognized explicit kwargs emit a non-breaking logger warning on closed directives."""
    logged_warnings = []
    monkeypatch.setattr(logger, "warn", lambda msg, *a, **kw: logged_warnings.append(msg))

    class UnknownKwargApp(metaclass=app_lang.ApplicationMeta):
        name = "unknown_kwarg_app"
        origin_type = "application"
        __module__ = "ramble.app"
        _language_types = ("shared", "application")

        shared_lang.figure_of_merit("f1", r"(\d+)", "1", log_file="out.log", z_typo=1, a_bogus=2)
        # Wrapper directive delegating to class_family should only warn once
        plat_lang.platform_family("x86_64", bogus_family_arg=True)

    assert "f1" in UnknownKwargApp.figures_of_merit[frozenset()][frozenset()]
    assert "x86_64" in UnknownKwargApp.class_families
    assert len(logged_warnings) == 2
    assert 'Directive "figure_of_merit" received unrecognized keyword argument(s)' in (
        logged_warnings[0]
    )
    assert '"a_bogus", "z_typo"' in logged_warnings[0]
    assert 'Directive "platform_family" received unrecognized keyword argument(s)' in (
        logged_warnings[1]
    )
    assert '"bogus_family_arg"' in logged_warnings[1]


def test_unknown_explicit_kwargs_warn_with_default_args_active(monkeypatch):
    """Unrecognized explicit kwargs still warn when default_args is active."""
    logged_warnings = []
    monkeypatch.setattr(logger, "warn", lambda msg, *a, **kw: logged_warnings.append(msg))

    class ActiveDefaultsApp(metaclass=app_lang.ApplicationMeta):
        name = "active_defaults_app"
        origin_type = "application"
        __module__ = "ramble.app"
        _language_types = ("shared", "application")

        with shared_lang.default_args(workload="wl1"):
            shared_lang.figure_of_merit("f1", r"(\d+)", "1", log_file="out.log", bad_explicit=True)

    assert "f1" in ActiveDefaultsApp.figures_of_merit[frozenset()][frozenset()]
    assert len(logged_warnings) == 1
    assert '"bad_explicit"' in logged_warnings[0]
    assert '"workload"' not in logged_warnings[0]


def test_unknown_kwarg_on_strict_directive_raises_typeerror_without_warning(monkeypatch):
    """Closed directives without **kwargs raise TypeError without a redundant logger warning."""
    logged_warnings = []
    monkeypatch.setattr(logger, "warn", lambda msg, *a, **kw: logged_warnings.append(msg))

    @DirectiveMeta.directive(dicts="strict_dict")
    def no_var_kw_dir(name):
        def _exec(obj):
            obj.strict_dict[name] = True

        return _exec

    with pytest.raises(TypeError, match="unexpected keyword argument"):
        no_var_kw_dir("x", bogus=1)

    assert logged_warnings == []


def test_unknown_explicit_kwargs_warn_on_instance_directive_call(monkeypatch):
    """Instance-level directive invocations also warn on unrecognized explicit kwargs."""
    logged_warnings = []
    monkeypatch.setattr(logger, "warn", lambda msg, *a, **kw: logged_warnings.append(msg))

    class InstanceWarnApp(metaclass=app_lang.ApplicationMeta):
        name = "instance_warn_app"
        origin_type = "application"
        __module__ = "ramble.app"
        _language_types = ("shared", "application")

    inst = InstanceWarnApp()
    inst.executable("run", "echo hi", unrecognized_arg=True)

    assert "run" in inst.executables[frozenset()]
    assert len(logged_warnings) == 1
    assert (
        'Directive "executable" received unrecognized keyword argument(s): "unrecognized_arg"'
        in logged_warnings[0]
    )


def test_deprecated_arg_configuration_validation():
    """Invalid DeprecatedArg or @directive kwargs metadata fails at definition time."""
    assert DeprecatedArg is UtilDeprecatedArg

    with pytest.raises(TypeError, match="without also setting deprecated_in"):
        DeprecatedArg(replacement="new_arg", removed_in="0.9.0")

    with pytest.raises(pkg_version.InvalidVersion):
        DeprecatedArg(replacement="new_arg", deprecated_in="not-a-version")

    with pytest.raises(pkg_version.InvalidVersion):
        DeprecatedArg(replacement="new_arg", deprecated_in="0.7.0", removed_in="not-a-version")

    with pytest.raises(ValueError, match="cannot be earlier than deprecated_in"):
        DeprecatedArg(replacement="new_arg", deprecated_in="0.9.0", removed_in="0.8.0")

    with pytest.raises(ValueError, match="does not accept \\*\\*kwargs"):

        @DirectiveMeta.directive(dicts=(), allow_extra_kwargs=True)
        def bad_open_dir(name):
            return lambda obj: None

    with pytest.raises(TypeError, match="must be a DeprecatedArg instance"):

        @DirectiveMeta.directive(
            dicts=(),
            deprecated_args={"old": "new"},
        )
        def bad_dep_type_dir(name, new=None):
            return lambda obj: None

    with pytest.raises(ValueError, match="cannot replace itself"):

        @DirectiveMeta.directive(
            dicts=(), deprecated_args={"same": DeprecatedArg(replacement="same")}
        )
        def bad_self_replace_dir(name, same=None):
            return lambda obj: None

    with pytest.raises(ValueError, match='unknown replacement "missing"'):

        @DirectiveMeta.directive(
            dicts=(), deprecated_args={"old": DeprecatedArg(replacement="missing")}
        )
        def bad_missing_replace_dir(name, target=None):
            return lambda obj: None

    with pytest.raises(ValueError, match="cannot also be a parameter"):

        @DirectiveMeta.directive(
            dicts=(), deprecated_args={"old": DeprecatedArg(replacement="target")}
        )
        def bad_duplicate_param_dir(name, target=None, old=None):
            return lambda obj: None


def test_deprecated_arg_alias_rewrites_and_warns(monkeypatch, deprecated_call):
    """Deprecated alias maps to replacement, emits DeprecatedWarning, and detects conflicts."""
    logged_warnings = []
    monkeypatch.setattr(logger, "warn", lambda msg, *a, **kw: logged_warnings.append(msg))

    @DirectiveMeta.directive(
        dicts="alias_items",
        deprecated_args={
            "old_path": DeprecatedArg(
                replacement="file_path",
                deprecated_in="0.7.0",
                removed_in="0.9.0",
            )
        },
    )
    def alias_directive(name, file_path="default.txt", **kwargs):
        def _exec(obj):
            obj.alias_items[name] = file_path

        return _exec

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")

        class AliasApp(metaclass=DirectiveMeta):
            name = "alias_app"
            __module__ = "ramble.app"
            _language_types = ("shared",)

            alias_directive("by_new", file_path="new.txt")
            alias_directive("by_old", old_path="old.txt")

    assert AliasApp.alias_items == {"by_new": "new.txt", "by_old": "old.txt"}
    assert len(logged_warnings) == 1
    assert (
        "Directive 'alias_directive' argument 'old_path' is deprecated as of v0.7.0 "
        "and will be removed in v0.9.0. Use 'file_path' instead."
    ) in logged_warnings[0]
    assert "unrecognized" not in logged_warnings[0]
    assert len(caught) == 1
    assert issubclass(caught[0].category, deprecation.DeprecatedWarning)
    assert "Use 'file_path' instead." in str(caught[0].message)
    assert caught[0].filename == __file__

    # Instance-level directive call also resolves deprecated aliases (fresh context warns again)
    inst = AliasApp()
    with deprecation_warning_context():
        with deprecated_call():
            inst.alias_directive("by_instance_old", old_path="inst.txt")
    assert inst.alias_items["by_instance_old"] == "inst.txt"

    # Passing both old and replacement in same call raises DirectiveError
    with pytest.raises(DirectiveError, match="conflicting arguments"):
        alias_directive("conflict", file_path="a.txt", old_path="b.txt")

    # Passing positional replacement and explicit deprecated kwarg raises DirectiveError
    with pytest.raises(DirectiveError, match="both positional argument"):
        alias_directive("pos_conflict", "a.txt", old_path="b.txt")

    # Too many positional args still falls through to Python's TypeError
    with pytest.raises(TypeError):
        alias_directive("a", "b", "extra_positional")


def test_deprecated_arg_in_default_args_and_overrides(deprecated_call):
    """Deprecated args in default_args map cleanly and allow overrides in inner layers."""

    @DirectiveMeta.directive(
        dicts="def_alias_items",
        deprecated_args={
            "old_path": DeprecatedArg(
                replacement="file_path",
                deprecated_in="0.7.0",
                removed_in="0.9.0",
            )
        },
    )
    def def_alias_dir(name, file_path="default.txt"):
        def _exec(obj):
            obj.def_alias_items[name] = file_path

        return _exec

    @DirectiveMeta.directive(dicts="unrelated_items")
    def unrelated_dir(name):
        def _exec(obj):
            obj.unrelated_items[name] = True

        return _exec

    class DefaultAliasApp(metaclass=DirectiveMeta):
        name = "default_alias_app"
        __module__ = "ramble.app"

        with shared_lang.default_args(old_path="from_default.txt"):
            # Unrelated directive does not trigger warning or fail
            with warnings.catch_warnings(record=True) as unrelated_warnings:
                warnings.simplefilter("always")
                unrelated_dir("u1")
            assert unrelated_warnings == []

            with deprecation_warning_context():
                with deprecated_call():
                    def_alias_dir("uses_default")
            with deprecation_warning_context():
                with deprecated_call():
                    def_alias_dir("explicit_kw_override", file_path="explicit.txt")
            with deprecation_warning_context():
                with deprecated_call():
                    def_alias_dir("explicit_pos_override", "positional.txt")
            with shared_lang.default_args(file_path="inner_default.txt"):
                with deprecation_warning_context():
                    with deprecated_call():
                        def_alias_dir("inner_override")

    assert DefaultAliasApp.def_alias_items == {
        "uses_default": "from_default.txt",
        "explicit_kw_override": "explicit.txt",
        "explicit_pos_override": "positional.txt",
        "inner_override": "inner_default.txt",
    }

    # Conflicting old + new within the same default_args layer raises DirectiveError
    with shared_lang.default_args(old_path="a.txt", file_path="b.txt"):
        with pytest.raises(DirectiveError, match="conflicting arguments"):
            def_alias_dir("same_layer_conflict")


def test_deprecated_arg_without_replacement(monkeypatch, deprecated_call):
    """Deprecated args with replacement=None work whether dropped from or kept in signature."""
    logged_warnings = []
    monkeypatch.setattr(logger, "warn", lambda msg, *a, **kw: logged_warnings.append(msg))

    @DirectiveMeta.directive(
        dicts="dropped_items",
        deprecated_args={
            "dead_flag": DeprecatedArg(
                replacement=None,
                deprecated_in="0.7.0",
                removed_in="0.9.0",
            )
        },
    )
    def dropped_dep_dir(name):
        def _exec(obj):
            obj.dropped_items[name] = True

        return _exec

    @DirectiveMeta.directive(
        dicts="kept_items",
        deprecated_args={
            "legacy_flag": DeprecatedArg(
                replacement=None,
                deprecated_in="0.7.0",
                removed_in="0.9.0",
                details="Stop setting legacy_flag.",
            )
        },
    )
    def kept_dep_dir(name, legacy_flag=False):
        def _exec(obj):
            obj.kept_items[name] = legacy_flag

        return _exec

    class NoReplacementApp(metaclass=DirectiveMeta):
        name = "no_replacement_app"
        __module__ = "ramble.app"

        with deprecation_warning_context():
            with warnings.catch_warnings(record=True) as w_drop:
                warnings.simplefilter("always")
                dropped_dep_dir("d1", dead_flag=True)
        assert len(w_drop) == 1
        assert "no replacement" in str(w_drop[0].message)

        with shared_lang.default_args(dead_flag=True):
            with deprecation_warning_context():
                with deprecated_call():
                    dropped_dep_dir("d2")

        with deprecation_warning_context():
            with warnings.catch_warnings(record=True) as w_kept_kw:
                warnings.simplefilter("always")
                kept_dep_dir("k_kw", legacy_flag=True)
        assert len(w_kept_kw) == 1
        assert "Stop setting legacy_flag." in str(w_kept_kw[0].message)

        with deprecation_warning_context():
            with warnings.catch_warnings(record=True) as w_kept_pos:
                warnings.simplefilter("always")
                kept_dep_dir("k_pos", True)
        assert len(w_kept_pos) == 1
        assert "Stop setting legacy_flag." in str(w_kept_pos[0].message)

        # Passing neither does not warn
        with warnings.catch_warnings(record=True) as w_clean:
            warnings.simplefilter("always")
            kept_dep_dir("k_clean")
        assert w_clean == []

    assert NoReplacementApp.dropped_items == {"d1": True, "d2": True}
    assert NoReplacementApp.kept_items == {"k_kw": True, "k_pos": True, "k_clean": False}
    assert len(logged_warnings) == 4
    assert all("is deprecated" in msg and "unrecognized" not in msg for msg in logged_warnings)


def test_deprecated_arg_version_lifecycle(monkeypatch):
    """DeprecatedArg honors immediate, pending, deprecated, and unsupported version states."""
    dep_immediate = DeprecatedArg(replacement="new_name")
    with warnings.catch_warnings(record=True) as w_imm:
        warnings.simplefilter("always")
        dep_immediate.warn("my_dir", "old_name")
    assert len(w_imm) == 1
    assert w_imm[0].category is deprecation.DeprecatedWarning

    dep_versioned = DeprecatedArg(
        replacement="new_name",
        deprecated_in="0.8.0",
        removed_in="0.9.0",
    )

    # Before deprecated_in: no warning
    monkeypatch.setattr(ramble, "ramble_version", "0.7.1")
    with warnings.catch_warnings(record=True) as w_before:
        warnings.simplefilter("always")
        dep_versioned.warn("my_dir", "old_name")
    assert w_before == []

    # At deprecated_in: DeprecatedWarning
    monkeypatch.setattr(ramble, "ramble_version", "0.8.0")
    with warnings.catch_warnings(record=True) as w_during:
        warnings.simplefilter("always")
        dep_versioned.warn("my_dir", "old_name")
    assert len(w_during) == 1
    assert w_during[0].category is deprecation.DeprecatedWarning

    # Invalid current_version is handled gracefully without crashing
    with warnings.catch_warnings(record=True) as w_invalid:
        warnings.simplefilter("always")
        dep_versioned.warn("my_dir", "old_name", current_version="dev-unparsable")
    assert w_invalid == []

    # At removed_in: UnsupportedWarning (caught by @deprecation.fail_if_not_removed)
    monkeypatch.setattr(ramble, "ramble_version", "0.9.0")
    with warnings.catch_warnings(record=True) as w_after:
        warnings.simplefilter("always")
        dep_versioned.warn("my_dir", "old_name")
    assert len(w_after) == 1
    assert w_after[0].category is deprecation.UnsupportedWarning

    @deprecation.fail_if_not_removed
    def _should_fail():
        dep_versioned.warn("my_dir", "old_name")

    with pytest.raises(AssertionError, match="should be removed"):
        _should_fail()


def test_prepare_directive_kwargs_unregistered_fallback():
    """Unregistered directive names pass explicit kwargs through unchanged."""
    assert DirectiveMeta._prepare_directive_kwargs("unregistered_dir", (), {"a": 1}) == {"a": 1}


def test_deprecated_arg_warn_visibility_and_context_dedup(monkeypatch):
    """DeprecatedArg.warn honors warn_user and deduplicates inside deprecation_warning_context."""
    logged_warnings = []
    monkeypatch.setattr(logger, "warn", lambda msg, *a, **kw: logged_warnings.append(msg))
    monkeypatch.setattr(ramble, "ramble_version", "0.8.0")

    dep_future = DeprecatedArg(replacement="new_name", deprecated_in="0.9.0")
    assert dep_future.warn("my_dir", "future_name") is False
    assert logged_warnings == []

    dep_active = DeprecatedArg(replacement="new_name", deprecated_in="0.7.0", removed_in="1.0.0")
    warned_set = set()
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        # Silent user call emits Python warning only
        assert (
            dep_active.warn("my_dir", "old_name", warn_user=False, warned_set=warned_set) is True
        )
        # Repeated silent call is fully deduplicated
        assert (
            dep_active.warn("my_dir", "old_name", warn_user=False, warned_set=warned_set) is True
        )
        # First user-visible call emits logger.warn without duplicating Python warning
        assert dep_active.warn("my_dir", "old_name", warn_user=True, warned_set=warned_set) is True
        # Repeated user-visible call is fully deduplicated
        assert dep_active.warn("my_dir", "old_name", warn_user=True, warned_set=warned_set) is True

    assert len(caught) == 1
    assert len(logged_warnings) == 1
    assert (
        "Directive 'my_dir' argument 'old_name' is deprecated as of v0.7.0 "
        "and will be removed in v1.0.0. Use 'new_name' instead."
    ) in logged_warnings[0]

    # Directive calls reuse the active deprecation_warning_context() automatically
    @DirectiveMeta.directive(
        dicts="ctx_items",
        deprecated_args={"old_name": dep_active},
    )
    def ctx_dir(name, new_name="default"):
        return lambda obj: None

    with deprecation_warning_context():
        with warnings.catch_warnings(record=True) as caught_ctx:
            warnings.simplefilter("always")
            ctx_dir("first", old_name="a")
            ctx_dir("second", old_name="b")
    assert len(caught_ctx) == 1
    assert len(logged_warnings) == 2

    # A new command context emits once again
    with deprecation_warning_context():
        with warnings.catch_warnings(record=True) as caught_next:
            warnings.simplefilter("always")
            ctx_dir("third", old_name="c")
    assert len(caught_next) == 1
    assert len(logged_warnings) == 3

    # Deprecated without removed_in formats cleanly
    dep_no_removal = DeprecatedArg(replacement="new_name", deprecated_in="0.7.0")
    with warnings.catch_warnings(record=True):
        warnings.simplefilter("always")
        dep_no_removal.warn("my_dir", "soft_old")
    assert (
        "Directive 'my_dir' argument 'soft_old' is deprecated as of v0.7.0. "
        "Use 'new_name' instead."
    ) in logged_warnings[-1]


def test_deprecated_arg_no_double_warning_across_default_args_and_override(monkeypatch):
    """A single call emits at most one warning per deprecated arg across default_args and args."""
    logged_warnings = []
    monkeypatch.setattr(logger, "warn", lambda msg, *a, **kw: logged_warnings.append(msg))
    # Clear command-level dedup context to verify per-call deduplication directly
    monkeypatch.setattr(deprecations_mod, "_warned_context_stack", [])

    @DirectiveMeta.directive(
        dicts="dedup_items",
        deprecated_args={
            "legacy_flag": DeprecatedArg(replacement=None, deprecated_in="0.7.0"),
            "old_path": DeprecatedArg(replacement="file_path", deprecated_in="0.7.0"),
        },
    )
    def dedup_dir(name, legacy_flag=False, file_path="default.txt"):
        def _exec(obj):
            obj.dedup_items[name] = (legacy_flag, file_path)

        return _exec

    with shared_lang.default_args(legacy_flag=True, old_path="from_default.txt"):
        with warnings.catch_warnings(record=True) as w_kw:
            warnings.simplefilter("always")
            dedup_dir("kw", legacy_flag=False, old_path="from_kw.txt")
        assert len(w_kw) == 2

        with warnings.catch_warnings(record=True) as w_pos:
            warnings.simplefilter("always")
            dedup_dir("pos", False)
        assert len(w_pos) == 2

    assert len(logged_warnings) == 4


def test_conflicting_deprecated_aliases_name_both_aliases():
    """Passing two deprecated aliases for the same replacement names both aliases."""

    @DirectiveMeta.directive(
        dicts="multi_alias_items",
        deprecated_args={
            "old_a": DeprecatedArg(replacement="target", deprecated_in="0.7.0"),
            "old_b": DeprecatedArg(replacement="target", deprecated_in="0.7.0"),
        },
    )
    def multi_alias_dir(name, target="default"):
        return lambda obj: None

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        with pytest.raises(
            DirectiveError,
            match='conflicting arguments "old_b" and "old_a".*Use only "target"',
        ):
            multi_alias_dir("x", old_a="1", old_b="2")


def test_nested_wrapper_directive_does_not_reapply_default_args():
    """Inner decorated directives do not re-inject filtered-out default_args."""

    @DirectiveMeta.directive(dicts="nested_items")
    def inner_dir(name, allowed="default", hidden="default"):
        def _exec(obj):
            obj.nested_items[name] = (allowed, hidden)

        return _exec

    @DirectiveMeta.directive(dicts="nested_items")
    def outer_dir(name, allowed="default"):
        return inner_dir(name, allowed=allowed)

    class NestedApp(metaclass=DirectiveMeta):
        name = "nested_app"
        __module__ = "ramble.app"
        _language_types = ("shared",)

        with shared_lang.default_args(allowed="from_default", hidden="should_not_leak"):
            outer_dir("class_call")

    assert NestedApp.nested_items["class_call"] == ("from_default", "default")

    inst = NestedApp()
    with shared_lang.default_args(allowed="should_not_leak", hidden="should_not_leak"):
        inst.outer_dir("inst_call")
    assert inst.nested_items["inst_call"] == ("default", "default")


def test_variable_ignores_error_context_and_warns(monkeypatch):
    """shared_language.variable warns about and ignores internal error_context."""
    logged_warnings = []
    monkeypatch.setattr(logger, "warn", lambda msg, *a, **kw: logged_warnings.append(msg))

    class BadVarApp(metaclass=DirectiveMeta):
        name = "bad_var_app"
        __module__ = "ramble.app"
        _language_types = ("shared",)

        shared_lang.variable(
            "bad_var",
            default="val",
            description="Invalid when",
            when=("a",),
            error_context="legacy_context",
        )

    with pytest.raises(DirectiveError, match="calls directive variable bad_var"):
        _ = BadVarApp.object_variables

    assert len(logged_warnings) == 1
    assert '"error_context"' in logged_warnings[0]
    assert "ignored" in logged_warnings[0]


def test_registered_deprecated_directive_args_sweep_catches_expired(monkeypatch):
    """The registered deprecated_args sweep fails when an entry is past removed_in."""
    from ramble.test.language.test_deprecate import (
        test_all_registered_deprecated_directive_args_not_expired,
    )

    @DirectiveMeta.directive(
        dicts=(),
        deprecated_args={
            "expired_arg": DeprecatedArg(
                replacement=None, deprecated_in="0.6.0", removed_in="0.7.0"
            )
        },
    )
    def expired_sweep_dir(name):
        return lambda obj: None

    monkeypatch.setattr(ramble, "ramble_version", "0.7.0")
    with pytest.raises(AssertionError, match="expired_arg.*unsupported as of 0.7.0"):
        test_all_registered_deprecated_directive_args_not_expired()
