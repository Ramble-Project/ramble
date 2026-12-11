# Copyright 2022-2026 The Ramble Authors
#
# Licensed under the Apache License, Version 2.0 <LICENSE-APACHE or
# https://www.apache.org/licenses/LICENSE-2.0> or the MIT license
# <LICENSE-MIT or https://opensource.org/licenses/MIT>, at your
# option. This file may not be copied, modified, or distributed
# except according to those terms.

"""This package contains the underlying implementation for the language
directives, which are to allow functions to be invoked at class level
"""

import abc
import collections
import copy
import functools
import inspect
import warnings
from typing import (
    Any,
    Callable,
    Dict,
    FrozenSet,
    List,
    NamedTuple,
    Optional,
    Sequence,
    Set,
    Tuple,
    Type,
    Union,
)

import deprecation
from packaging import version as pkg_version

import ramble
import ramble.language.language_helpers
from ramble.error import DirectiveError
from ramble.util import directives
from ramble.util.logger import logger

__all__ = ["DeprecatedArg", "DirectiveMeta", "DirectiveDictDescriptor", "DirectiveError"]


def _impossible_when_warning(directive_name, obj_type, obj_name, message, args, kwargs):
    arg_lines = ["Directive Arguments:"] + [f" - {arg}" for arg in args] if args else []
    kwarg_lines = (
        ["Directive Keyword Arguments:"] + [f"  {k} = {v}" for k, v in kwargs.items()]
        if kwargs
        else []
    )

    parts = [
        f'Directive "{directive_name}"'
        f'{f" in {obj_type} {obj_name}" if obj_name and obj_type else ""} '
        "has an impossible when condition:",
        message,
        *arg_lines,
        *kwarg_lines,
    ]

    logger.warn("\n".join(parts))


def _warn_unknown_kwargs(directive_name: str, unknown_kwargs: Sequence[str]) -> None:
    args_str = ", ".join(f'"{k}"' for k in sorted(unknown_kwargs))
    logger.warn(
        f'Directive "{directive_name}" received unrecognized keyword argument(s): '
        f"{args_str}. Unrecognized keyword arguments are ignored and will "
        "become an error in a future release."
    )


class DeprecatedArg:
    """Metadata describing a deprecated directive keyword argument.

    Args:
        replacement (str | None): Name of the replacement parameter, or ``None`` if the
            argument is being removed without a replacement.
        deprecated_in (str | None): Version in which the argument was deprecated. When
            ``None``, the deprecation warning is active immediately.
        removed_in (str | None): Version in which the argument will be removed. Requires
            ``deprecated_in`` to be set.
        details (str): Optional custom deprecation details message. When omitted, a default
            message is generated from ``replacement``.
    """

    __slots__ = (
        "replacement",
        "deprecated_in",
        "removed_in",
        "details",
        "_deprecated_in_ver",
        "_removed_in_ver",
    )

    def __init__(
        self,
        replacement: Optional[str] = None,
        deprecated_in: Optional[str] = None,
        removed_in: Optional[str] = None,
        details: str = "",
    ) -> None:
        if deprecated_in is None and removed_in is not None:
            raise TypeError("Cannot set removed_in to a value without also setting deprecated_in")
        self.replacement = replacement
        self.deprecated_in = deprecated_in
        self.removed_in = removed_in
        self.details = details
        self._deprecated_in_ver = (
            pkg_version.Version(deprecated_in) if deprecated_in is not None else None
        )
        self._removed_in_ver = pkg_version.Version(removed_in) if removed_in is not None else None

    def warn(
        self,
        directive_name: str,
        arg_name: str,
        current_version: Optional[str] = None,
        stacklevel: int = 3,
    ) -> None:
        """Emit a deprecation or unsupported warning for this argument."""
        ver_str = ramble.ramble_version if current_version is None else current_version

        is_deprecated = False
        is_unsupported = False

        if self._deprecated_in_ver is None:
            is_deprecated = True
        else:
            parsed_current = pkg_version.Version(ver_str)
            if self._removed_in_ver is not None and parsed_current >= self._removed_in_ver:
                is_unsupported = True
            elif parsed_current >= self._deprecated_in_ver:
                is_deprecated = True

        if not (is_deprecated or is_unsupported):
            return

        details = self.details
        if not details:
            if self.replacement is not None:
                details = f"Use '{self.replacement}' instead."
            else:
                details = "It has no replacement and will be removed."

        warning_cls = (
            deprecation.UnsupportedWarning if is_unsupported else deprecation.DeprecatedWarning
        )
        subject = f"Directive '{directive_name}' argument '{arg_name}'"
        warning = warning_cls(subject, self.deprecated_in, self.removed_in, details)
        warnings.warn(warning, stacklevel=stacklevel)


class _DirectiveArgSpec(NamedTuple):
    """Cached signature and keyword-argument metadata for a registered directive."""

    signature: inspect.Signature
    accepted_params: FrozenSet[str]
    accepts_var_keyword: bool
    has_when: bool
    allow_extra_kwargs: bool
    deprecated_args: Dict[str, DeprecatedArg]


_UNSET = object()


def _copy_directive_value(val: Any) -> Any:
    """Fast copy helper for directive values.

    Returns primitives and immutables directly, allocates new empty containers
    for empty collections, and deepcopies populated collections for isolation.
    """
    if val is None or isinstance(val, (int, float, str, bool, tuple, frozenset)):
        return val
    if not val:
        return type(val)()
    return copy.deepcopy(val)


def ensure_instance_directive_copy(obj: Any, dict_name: str) -> None:
    """Ensure an instance has its own copy of a directive dictionary before mutation."""
    if dict_name not in obj.__dict__ and hasattr(obj, dict_name):
        obj.__dict__[dict_name] = _copy_directive_value(getattr(obj, dict_name))


def get_preferred_version(obj: Any) -> Optional[Any]:
    """Return the preferred version from ``obj.known_versions``, or ``None``."""
    for ver in getattr(obj, "known_versions", {}).values():
        if getattr(ver, "preferred", False):
            return ver
    return None


def set_preferred_version(obj: Any, value: Optional[Any]) -> None:
    """Replace the preferred version in ``obj.known_versions`` (or clear it if ``None``)."""
    if not hasattr(obj, "known_versions"):
        return
    if not isinstance(obj, type):
        ensure_instance_directive_copy(obj, "known_versions")
    for ver in obj.known_versions.values():
        if hasattr(ver, "preferred"):
            ver.preferred = False
    if value is not None:
        # Avoid mutating a version object owned by another class or instance.
        if not any(ver is value for ver in obj.known_versions.values()):
            value = value.copy() if hasattr(value, "copy") else copy.copy(value)
        try:
            value.preferred = True
        except (AttributeError, TypeError):
            pass
        ver_key = (
            getattr(value, "version_num", None)
            or getattr(value, "version_number", None)
            or getattr(value, "version", None)
            or value
        )
        obj.known_versions[str(ver_key)] = value


class DirectiveDictDescriptor:
    """A descriptor that lazily executes directives on first access."""

    def __init__(self, name: str) -> None:
        self.name = name
        self.private_name = f"_{name}"

    def _evaluate_class(self, cls: type) -> Any:
        """Lazily evaluate directives on the class if not already done."""
        val = cls.__dict__.get(self.private_name, _UNSET)
        if val is not _UNSET:
            return val

        dicts_to_init, directives_to_run = DirectiveMeta.get_cached_execution_plan(self.name)
        class_values = getattr(cls, "_class_directive_values", {})
        initialized_dicts = []
        for dictionary in dicts_to_init:
            if cls.__dict__.get(f"_{dictionary}", _UNSET) is _UNSET:
                if dictionary in class_values:
                    init_val = class_values[dictionary]
                else:
                    init_val = DirectiveMeta._directive_init_values.get(dictionary, {})
                setattr(cls, f"_{dictionary}", _copy_directive_value(init_val))
                initialized_dicts.append(dictionary)

        directives_list = getattr(cls, "_directives_to_be_executed", [])
        DirectiveMeta._executing_directives_depth += 1
        try:
            for directive_name, directive in directives_list:
                if directive_name in directives_to_run:
                    directive(cls)
        except Exception:
            for dictionary in initialized_dicts:
                setattr(cls, f"_{dictionary}", _UNSET)
            raise
        finally:
            DirectiveMeta._executing_directives_depth -= 1

        res = cls.__dict__.get(self.private_name, _UNSET)
        return res if res is not _UNSET else None

    def __get__(self, obj: Any, objtype: Optional[type] = None) -> Any:
        if obj is None and objtype is None:
            return self
        target_cls = objtype if objtype is not None else type(obj)
        return self._evaluate_class(target_cls)


class DirectiveMeta(abc.ABCMeta):
    """Flushes the directives that were temporarily stored in the staging
    area into the package.
    """

    # Depth counter indicating whether directives are actively being executed
    _executing_directives_depth: int = 0
    # Depth counter tracking nested directive wrapper calls (e.g. wrapper directives)
    _directive_call_depth: int = 0

    # Registry mapping directive_name -> Tuple[dict_name, ...]
    _directive_to_dicts: Dict[str, Tuple[str, ...]] = {}
    _dict_to_directives: Dict[str, List[str]] = collections.defaultdict(list)
    # Cache of DirectiveDictDescriptor instances
    _descriptor_cache: Dict[str, DirectiveDictDescriptor] = {}
    # Cache of execution plans: dict_name -> (dicts_to_init, set_of_directives_to_run)
    _execution_plan_cache: Dict[str, Tuple[List[str], Set[str]]] = {}
    # Set of all known directive dictionary names
    _directive_dict_names: Set[str] = set()
    # Map of dict_name -> initial value template
    _directive_init_values: Dict[str, Any] = {}
    # List of directives to be executed for the class being defined, preserving definition order
    _directives_to_be_executed: List[Tuple[str, Any]] = []
    # Directive functions, argument specs, and language types
    _directive_functions: Dict[str, Callable[..., Any]] = {}
    _directive_arg_specs: Dict[str, _DirectiveArgSpec] = {}
    _directive_types: Dict[str, str] = {}
    # Workload-related dictionaries referenced by environment_variable in shared_language
    # that belong exclusively to applications
    _cross_boundary_app_dicts: Set[str] = {
        "workloads",
        "workload_groups",
        "workload_group_vars",
        "workload_group_env_vars",
    }
    # Dynamic mapping of object types to their exclusive directive dictionaries
    _type_scoped_dicts: Dict[str, Set[str]] = collections.defaultdict(set)
    # Set of dictionaries registered by shared directives
    _shared_dict_names: Set[str] = set()
    _when_constraints_from_context: List[str] = []
    _default_args: List[dict] = []

    @staticmethod
    def push_to_context(when_condition: str) -> None:
        """Push a when condition onto the context stack."""
        DirectiveMeta._when_constraints_from_context.append(when_condition)
        impossible, message = ramble.language.language_helpers.is_when_impossible(
            DirectiveMeta._when_constraints_from_context
        )
        if impossible:
            logger.warn(f"Entering an impossible 'when' context: {message}")

    @staticmethod
    def pop_from_context() -> str:
        """Pop the last when condition from the context stack."""
        return DirectiveMeta._when_constraints_from_context.pop()

    @staticmethod
    def push_default_args(default_args: Dict[str, Any]) -> None:
        """Push default arguments onto the stack."""
        DirectiveMeta._default_args.append(default_args)

    @staticmethod
    def pop_default_args() -> dict:
        """Pop default arguments from the stack."""
        return DirectiveMeta._default_args.pop()

    @classmethod
    def __prepare__(metacls, *args: Any, **kwds: Any) -> Any:
        DirectiveMeta._directives_to_be_executed.clear()
        DirectiveMeta._when_constraints_from_context.clear()
        DirectiveMeta._default_args.clear()
        return super().__prepare__(*args, **kwds)

    def __new__(
        cls: Type["DirectiveMeta"], name: str, bases: tuple, attr_dict: dict
    ) -> "DirectiveMeta":
        # Determine language types to scope descriptors
        lang_types = set(attr_dict.get("_language_types", []))
        for base in bases:
            lang_types |= set(getattr(base, "_language_types", []))

        if lang_types:
            relevant_dicts = set()
            for d in DirectiveMeta._directive_dict_names:
                scoped_types = [
                    t for t, dicts in DirectiveMeta._type_scoped_dicts.items() if d in dicts
                ]
                if not scoped_types or any(t in lang_types for t in scoped_types):
                    relevant_dicts.add(d)
        else:
            relevant_dicts = set(DirectiveMeta._directive_dict_names)

        # Initialize the attribute containing the list of directives
        # to be executed following MRO order and class definition order.
        merged: List[Tuple[str, Any]] = []
        sources = [getattr(b, "_directives_to_be_executed", None) or [] for b in reversed(bases)]
        for source in sources:
            merged.extend(source)

        # Collect class-level attribute initial values
        class_directive_values = {}
        for base in reversed(bases):
            if hasattr(base, "_class_directive_values"):
                class_directive_values.update(base._class_directive_values)

        # Add descriptors for known directive dictionaries
        for dict_name in relevant_dicts:
            if dict_name in attr_dict and attr_dict[
                dict_name
            ] is not DirectiveMeta._get_descriptor(dict_name):
                val = attr_dict.pop(dict_name)
                default_init = DirectiveMeta._directive_init_values.get(dict_name, {})
                if default_init is None or isinstance(val, type(default_init)):
                    class_directive_values[dict_name] = val
            attr_dict.setdefault(f"_{dict_name}", _UNSET)
            attr_dict[dict_name] = DirectiveMeta._get_descriptor(dict_name)

        attr_dict["_class_directive_values"] = class_directive_values

        defining_id = object()
        for _, directive in DirectiveMeta._directives_to_be_executed:
            try:
                directive._defining_class = defining_id
            except (AttributeError, TypeError):
                pass

        merged.extend(DirectiveMeta._directives_to_be_executed)
        DirectiveMeta._directives_to_be_executed.clear()

        # Deduplicate directives by callable identity to prevent double execution
        seen_fns = set()
        deduped: List[Tuple[str, Any]] = []
        for directive_name, fn in merged:
            if fn not in seen_fns:
                seen_fns.add(fn)
                deduped.append((directive_name, fn))
        merged = deduped

        attr_dict["_directives_to_be_executed"] = merged
        attr_dict["_directive_functions"] = dict(DirectiveMeta._directive_functions)
        attr_dict["_directive_types"] = dict(DirectiveMeta._directive_types)
        attr_dict["_directive_dict_names"] = relevant_dicts

        return super().__new__(cls, name, bases, attr_dict)

    def __init__(cls: "DirectiveMeta", name: str, bases: tuple, attr_dict: dict) -> None:
        super().__init__(name, bases, attr_dict)
        directives.define_directive_methods_on_class(cls)

        # Execute eager directives (directives without target dictionaries)
        DirectiveMeta._executing_directives_depth += 1
        try:
            for directive_name, directive in getattr(cls, "_directives_to_be_executed", []):
                if not DirectiveMeta._directive_to_dicts.get(directive_name):
                    directive(cls)
        finally:
            DirectiveMeta._executing_directives_depth -= 1

    def __setattr__(cls: "DirectiveMeta", name: str, value: Any) -> None:
        if name in DirectiveMeta._directive_dict_names:
            super().__setattr__(f"_{name}", value)
        else:
            super().__setattr__(name, value)

    @classmethod
    def register_directive(cls, name: str, dicts: Tuple[str, ...]) -> None:
        """Called by directive decorator to register relationships."""
        DirectiveMeta._execution_plan_cache.clear()
        DirectiveMeta._directive_to_dicts[name] = dicts
        for d in dicts:
            if name not in DirectiveMeta._dict_to_directives[d]:
                DirectiveMeta._dict_to_directives[d].append(name)

    @staticmethod
    def _get_descriptor(name: str) -> DirectiveDictDescriptor:
        """Returns a singleton descriptor for the given dictionary name."""
        if name not in DirectiveMeta._descriptor_cache:
            DirectiveMeta._descriptor_cache[name] = DirectiveDictDescriptor(name)
        return DirectiveMeta._descriptor_cache[name]

    @staticmethod
    def get_cached_execution_plan(target_dict: str) -> Tuple[List[str], Set[str]]:
        """Returns cached execution plan with directives as a set for O(1) membership check."""
        if target_dict not in DirectiveMeta._execution_plan_cache:
            dicts_to_init, directives_to_run = DirectiveMeta._get_execution_plan(target_dict)
            DirectiveMeta._execution_plan_cache[target_dict] = (
                dicts_to_init,
                set(directives_to_run),
            )
        return DirectiveMeta._execution_plan_cache[target_dict]

    @property
    def preferred_version(cls: "DirectiveMeta") -> Optional[Any]:
        return get_preferred_version(cls)

    @preferred_version.setter
    def preferred_version(cls: "DirectiveMeta", value: Optional[Any]) -> None:
        set_preferred_version(cls, value)

    @staticmethod
    def _get_execution_plan(target_dict: str) -> Tuple[List[str], List[str]]:
        """Calculates the closure of dicts and directives needed to populate target_dict."""
        dicts_involved = {target_dict}
        directives_involved: List[str] = []
        stack = [target_dict]

        while stack:
            current_dict = stack.pop()

            for directive_name in DirectiveMeta._dict_to_directives.get(current_dict, ()):
                if directive_name in directives_involved:
                    continue

                directives_involved.append(directive_name)

                for other_dict in DirectiveMeta._directive_to_dicts.get(directive_name, ()):
                    if other_dict not in dicts_involved:
                        dicts_involved.add(other_dict)
                        stack.append(other_dict)

        return sorted(dicts_involved), directives_involved

    @staticmethod
    def _build_arg_spec(
        decorated_function: Callable[..., Any],
        allow_extra_kwargs: bool,
        deprecated_args: Optional[Dict[str, Any]],
    ) -> _DirectiveArgSpec:
        func_name = decorated_function.__name__
        sig = inspect.signature(decorated_function)
        accepted_params = frozenset(
            param_name
            for param_name, param in sig.parameters.items()
            if param.kind
            in (inspect.Parameter.POSITIONAL_OR_KEYWORD, inspect.Parameter.KEYWORD_ONLY)
        )
        accepts_var_keyword = any(
            param.kind == inspect.Parameter.VAR_KEYWORD for param in sig.parameters.values()
        )
        if allow_extra_kwargs and not accepts_var_keyword:
            raise ValueError(
                f'Directive "{func_name}" sets allow_extra_kwargs=True '
                "but does not accept **kwargs"
            )

        validated_deprecated: Dict[str, DeprecatedArg] = {}
        if deprecated_args:
            for old_name, dep in deprecated_args.items():
                if not isinstance(dep, DeprecatedArg):
                    raise TypeError(
                        f'Directive "{func_name}" deprecated_args entry "{old_name}" '
                        f"must be a DeprecatedArg instance, got {type(dep)}"
                    )
                if dep.replacement is not None:
                    if dep.replacement == old_name:
                        raise ValueError(
                            f'Directive "{func_name}" deprecated_args entry "{old_name}" '
                            "cannot replace itself"
                        )
                    if dep.replacement not in accepted_params:
                        raise ValueError(
                            f'Directive "{func_name}" deprecated_args entry "{old_name}" '
                            f'references unknown replacement "{dep.replacement}"'
                        )
                    if old_name in accepted_params:
                        raise ValueError(
                            f'Directive "{func_name}" deprecated_args entry "{old_name}" '
                            "with a replacement cannot also be a parameter in the directive "
                            "signature"
                        )
                validated_deprecated[old_name] = dep

        return _DirectiveArgSpec(
            signature=sig,
            accepted_params=accepted_params,
            accepts_var_keyword=accepts_var_keyword,
            has_when="when" in accepted_params,
            allow_extra_kwargs=allow_extra_kwargs,
            deprecated_args=validated_deprecated,
        )

    @classmethod
    def _prepare_directive_kwargs(
        cls,
        func_name: str,
        args: Tuple[Any, ...],
        explicit_kwargs: Dict[str, Any],
        apply_default_args: bool = True,
        warn_unknown: bool = True,
        warn_stacklevel: int = 4,
    ) -> Dict[str, Any]:
        """Filter default_args, resolve deprecated_args, and warn on unknown explicit kwargs."""
        arg_spec = DirectiveMeta._directive_arg_specs.get(func_name)
        if arg_spec is None:
            return explicit_kwargs

        has_defaults = apply_default_args and bool(DirectiveMeta._default_args)
        if not has_defaults and not arg_spec.deprecated_args:
            if warn_unknown and not arg_spec.allow_extra_kwargs and arg_spec.accepts_var_keyword:
                unknown_kwargs = [k for k in explicit_kwargs if k not in arg_spec.accepted_params]
                if unknown_kwargs:
                    _warn_unknown_kwargs(func_name, unknown_kwargs)
            return explicit_kwargs

        bound_positional: Set[str] = set()
        if args:
            try:
                bound_positional = set(arg_spec.signature.bind_partial(*args).arguments.keys())
            except TypeError:
                bound_positional = set()

        if arg_spec.deprecated_args and bound_positional:
            for dep_name, dep_spec in arg_spec.deprecated_args.items():
                if dep_spec.replacement is None and dep_name in bound_positional:
                    dep_spec.warn(func_name, dep_name, stacklevel=warn_stacklevel)

        def _resolve_layer(
            layer: Dict[str, Any],
            is_default_layer: bool,
        ) -> Dict[str, Any]:
            resolved: Dict[str, Any] = {}
            deprecated_present: List[Tuple[str, Any, DeprecatedArg]] = []
            for k, v in layer.items():
                if k in arg_spec.deprecated_args:
                    deprecated_present.append((k, v, arg_spec.deprecated_args[k]))
                elif (
                    not is_default_layer
                    or arg_spec.allow_extra_kwargs
                    or k in arg_spec.accepted_params
                ):
                    resolved[k] = v

            for old_name, val, dep_spec in deprecated_present:
                if dep_spec.replacement is not None:
                    if dep_spec.replacement in resolved:
                        raise DirectiveError(
                            f'Directive "{func_name}" received conflicting arguments '
                            f'"{old_name}" and "{dep_spec.replacement}". '
                            f'Use only "{dep_spec.replacement}".'
                        )
                    if not is_default_layer and dep_spec.replacement in bound_positional:
                        raise DirectiveError(
                            f'Directive "{func_name}" received both positional argument '
                            f'"{dep_spec.replacement}" and deprecated keyword argument '
                            f'"{old_name}". Use only "{dep_spec.replacement}".'
                        )
                    dep_spec.warn(func_name, old_name, stacklevel=warn_stacklevel + 1)
                    resolved[dep_spec.replacement] = val
                else:
                    if is_default_layer or old_name not in bound_positional:
                        dep_spec.warn(func_name, old_name, stacklevel=warn_stacklevel + 1)
                    if old_name in arg_spec.accepted_params:
                        resolved[old_name] = val

            return resolved

        resolved_explicit = _resolve_layer(explicit_kwargs, is_default_layer=False)

        if warn_unknown and not arg_spec.allow_extra_kwargs and arg_spec.accepts_var_keyword:
            unknown_kwargs = [k for k in resolved_explicit if k not in arg_spec.accepted_params]
            if unknown_kwargs:
                _warn_unknown_kwargs(func_name, unknown_kwargs)

        if has_defaults:
            kwargs: Dict[str, Any] = {}
            for default_layer in DirectiveMeta._default_args:
                kwargs.update(_resolve_layer(default_layer, is_default_layer=True))
            for param_name in bound_positional:
                kwargs.pop(param_name, None)
            kwargs.update(resolved_explicit)
            return kwargs

        return resolved_explicit

    @classmethod
    def directive(
        cls: Type["DirectiveMeta"],
        dicts: Union[Sequence[str], str, None] = None,
        init_value: Any = _UNSET,
        language_type: str = "shared",
        allow_extra_kwargs: bool = False,
        deprecated_args: Optional[dict] = None,
    ) -> Callable[..., Any]:
        """Decorator for Ramble directives.

        Args:
            dicts: Target directive dictionary name(s) populated by this directive.
            init_value: Optional initial value template for the registered directive dictionaries.
            language_type: Language namespace for this directive (e.g. ``"shared"``,
                ``"application"``, ``"modifier"``).
            allow_extra_kwargs: Whether this directive intentionally accepts arbitrary
                extra keyword arguments via ``**kwargs``. Defaults to ``False``.
            deprecated_args: Optional mapping of deprecated keyword argument names to
                :class:`DeprecatedArg` specifications.
        """
        if dicts is None or dicts == ():
            dicts_tuple: Tuple[str, ...] = ()
        elif isinstance(dicts, str):
            dicts_tuple = (dicts,)
        elif isinstance(dicts, Sequence):
            dicts_tuple = tuple(dicts)
        else:
            message = f"dicts arg must be list, tuple, or string. Found {type(dicts)}"
            raise TypeError(message)

        # Add the dictionary names and auto-register type scoping
        for attr_name in dicts_tuple:
            DirectiveMeta._directive_dict_names.add(attr_name)
            if init_value is not _UNSET:
                DirectiveMeta._directive_init_values[attr_name] = init_value
            elif attr_name not in DirectiveMeta._directive_init_values:
                DirectiveMeta._directive_init_values[attr_name] = {}

            if language_type == "shared":
                if attr_name not in DirectiveMeta._cross_boundary_app_dicts:
                    DirectiveMeta._shared_dict_names.add(attr_name)
                    for type_set in DirectiveMeta._type_scoped_dicts.values():
                        type_set.discard(attr_name)
                else:
                    DirectiveMeta._type_scoped_dicts["application"].add(attr_name)
            else:
                if attr_name not in DirectiveMeta._shared_dict_names:
                    DirectiveMeta._type_scoped_dicts[language_type].add(attr_name)

        def _decorator(decorated_function: Callable[..., Any]) -> Callable[..., Any]:
            func_name = decorated_function.__name__
            arg_spec = DirectiveMeta._build_arg_spec(
                decorated_function,
                allow_extra_kwargs=allow_extra_kwargs,
                deprecated_args=deprecated_args,
            )
            DirectiveMeta.register_directive(func_name, dicts_tuple)
            DirectiveMeta._directive_types[func_name] = language_type
            DirectiveMeta._directive_functions[func_name] = decorated_function
            DirectiveMeta._directive_arg_specs[func_name] = arg_spec

            @functools.wraps(decorated_function)
            def _wrapper(*args: Any, **_kwargs: Any) -> Any:
                kwargs = DirectiveMeta._prepare_directive_kwargs(
                    func_name,
                    args,
                    _kwargs,
                    apply_default_args=True,
                    warn_unknown=(DirectiveMeta._directive_call_depth == 0),
                    warn_stacklevel=4,
                )

                # Inject when arguments from the context
                if DirectiveMeta._when_constraints_from_context:
                    if not arg_spec.has_when:
                        msg = (
                            f'directive "{decorated_function.__name__}" cannot be used '
                            'within a "when" context since it does not support a "when=" argument'
                        )
                        raise DirectiveError(msg)

                    when_constraints = list(DirectiveMeta._when_constraints_from_context)

                    if kwargs.get("when"):
                        when_arg = kwargs["when"]
                        directive_id = str(args[0]) if args else ""
                        when_list = ramble.language.language_helpers.build_when_list(
                            when_arg,
                            "DirectiveMeta",
                            directive_id,
                            decorated_function.__name__,
                        )
                        when_constraints.extend(when_list)

                    kwargs["when"] = when_constraints

                if "when" in kwargs:
                    impossible, message = ramble.language.language_helpers.is_when_impossible(
                        kwargs["when"]
                    )
                    if impossible:

                        def _warn_impossible(obj):
                            obj_type = getattr(obj, "origin_type", "")
                            obj_name = getattr(obj, "name", "")
                            _impossible_when_warning(
                                decorated_function.__name__,
                                obj_type,
                                obj_name,
                                message,
                                args,
                                kwargs,
                            )

                        DirectiveMeta._directives_to_be_executed.append(
                            (func_name, _warn_impossible)
                        )
                        return _warn_impossible

                # Handle nested directives passed as arguments
                def remove_directives(arg):
                    if isinstance(arg, (list, tuple, set)):
                        for a in arg:
                            remove_directives(a)
                    elif isinstance(arg, dict):
                        for a in arg.values():
                            remove_directives(a)
                    elif callable(arg):
                        DirectiveMeta._directives_to_be_executed = [
                            (n, fn)
                            for n, fn in DirectiveMeta._directives_to_be_executed
                            if fn is not arg
                        ]

                remove_directives(args)
                remove_directives(list(kwargs.values()))

                DirectiveMeta._directive_call_depth += 1
                try:
                    result = decorated_function(*args, **kwargs)
                finally:
                    DirectiveMeta._directive_call_depth -= 1

                if result is not None and DirectiveMeta._executing_directives_depth == 0:
                    if isinstance(result, Sequence) and not isinstance(result, (str, bytes)):
                        for item in result:
                            DirectiveMeta._directives_to_be_executed.append((func_name, item))
                    else:
                        DirectiveMeta._directives_to_be_executed.append((func_name, result))

                return result

            return _wrapper

        return _decorator
