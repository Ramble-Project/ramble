# Copyright 2022-2026 The Ramble Authors
#
# Licensed under the Apache License, Version 2.0 <LICENSE-APACHE or
# https://www.apache.org/licenses/LICENSE-2.0> or the MIT license
# <LICENSE-MIT or https://opensource.org/licenses/MIT>, at your
# option. This file may not be copied, modified, or distributed
# except according to those terms.
"""Utilities for modifying environment variables and generating shell commands."""

import collections
import inspect
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from typing import (
    Any,
    Callable,
    Dict,
    Iterable,
    Iterator,
    List,
    Mapping,
    MutableMapping,
    Optional,
    Sequence,
    Set,
    Tuple,
)

from ramble.util.logger import logger
from ramble.util.shell_utils import get_compatible_base_shell

#: Enable stack-trace capture on newly created EnvironmentModifications instances.
tracing_enabled: bool = False

_FIND_UNSAFE = re.compile(r"[^\w@%+=:,./-]", re.ASCII).search
_REGEX_META = re.compile(r"[.+*?^$()\[\]{}|\\]")

# Mapping from base shell name to (set_template, unset_template).
_SHELL_TEMPLATES: Dict[str, Tuple[str, str]] = {
    "sh": ("export {0}={1};\n", "unset {0};\n"),
    "csh": ("setenv {0} {1};\n", "unsetenv {0};\n"),
    "fish": ("set -gx {0} {1};\n", "set -e {0};\n"),
    "bat": ('set "{0}={1}"\n', 'set "{0}="\n'),
}

# Shell internals and Environment Modules / Lmod state ignored when diffing sourced scripts.
_DEFAULT_SOURCING_BLACKLIST: Tuple[str, ...] = (
    "SHLVL",
    "_",
    "PWD",
    "OLDPWD",
    "PS1",
    "PS2",
    "ENV",
    "LOADEDMODULES",
    "_LMFILES_",
    "BASH_FUNC_module()",
    "MODULEPATH",
    "MODULES_(.*)",
    r"(\w*)_mod(quar|share)",
    r"LMOD_(.*)",
    "MODULERCFILE",
)


def cmd_quote(s: str) -> str:
    """Return a shell-escaped version of *s* using double quotes.

    Similar to :func:`shlex.quote`, but wraps unsafe strings in double quotes
    rather than single quotes so environment variable references like ``${VAR}``
    expand at runtime.
    """
    if not s:
        return '""'
    if _FIND_UNSAFE(s) is None:
        return s
    return '"' + s.replace('"', '\\"') + '"'


def _find_path_separator(*values: str) -> Optional[str]:
    if any("://" in v for v in values):
        return None
    seps: Tuple[str, ...] = (";",) if sys.platform == "win32" else (":", ";")
    for sep in seps:
        if any(sep in v for v in values):
            return sep
    return None


def _find_sublist(haystack: Sequence[str], needle: Sequence[str]) -> Optional[int]:
    n = len(needle)
    if n == 0 or n > len(haystack):
        return None
    target = list(needle)
    for idx in range(len(haystack) - n + 1):
        if list(haystack[idx : idx + n]) == target:
            return idx
    return None


def _sanitize_environment(
    environment: Mapping[str, str],
    blacklist: Sequence[str],
    whitelist: Sequence[str],
) -> Dict[str, str]:
    def _matching(names: Set[str], patterns: Sequence[str]) -> Set[str]:
        matched = names & set(patterns)
        for pat in patterns:
            if _REGEX_META.search(pat):
                compiled = re.compile(pat)
                matched.update(name for name in names if compiled.match(name))
        return matched

    sanitized = dict(environment)
    to_prune = _matching(set(sanitized), blacklist)
    if whitelist:
        to_prune -= _matching(to_prune, whitelist)
    for key in to_prune:
        sanitized.pop(key, None)
    return sanitized


class EnvModifier:
    """Base class for a single environment variable modification."""

    default_separator: str = os.pathsep

    def __init__(
        self,
        name: str,
        value: Any = None,
        separator: Optional[str] = None,
        **kwargs: Any,
    ) -> None:
        self.name: str = name
        self.value: Any = value
        self.separator: str = self.default_separator if separator is None else separator
        self.args: Dict[str, Any] = {"name": name, "separator": self.separator, **kwargs}
        if value is not None:
            self.args["value"] = value

    def execute(self, env: MutableMapping[str, str]) -> None:
        """Apply this modification in place to *env*."""
        raise NotImplementedError

    def __eq__(self, other: object) -> bool:
        return (
            type(self) is type(other)
            and isinstance(other, EnvModifier)
            and self.name == other.name
            and self.value == other.value
            and self.separator == other.separator
        )

    def __repr__(self) -> str:
        return (
            f"{type(self).__name__}(name={self.name!r}, "
            f"value={self.value!r}, separator={self.separator!r})"
        )


class SetEnv(EnvModifier):
    """Set an environment variable to a string value."""

    def execute(self, env: MutableMapping[str, str]) -> None:
        val = str(self.value)
        logger.debug(f"SetEnv: {self.name}={val}", level=3)
        env[self.name] = val


class UnsetEnv(EnvModifier):
    """Unset an environment variable."""

    def __init__(self, name: str, **kwargs: Any) -> None:
        super().__init__(name, value=None, **kwargs)

    def execute(self, env: MutableMapping[str, str]) -> None:
        logger.debug(f"UnsetEnv: {self.name}", level=3)
        env.pop(self.name, None)


class AppendFlagsEnv(EnvModifier):
    """Append a flag or value to an environment variable using *separator*."""

    default_separator: str = " "

    def execute(self, env: MutableMapping[str, str]) -> None:
        val = str(self.value)
        logger.debug(f"AppendFlagsEnv: {self.name}={val}", level=3)
        existing = env.get(self.name)
        env[self.name] = f"{existing}{self.separator}{val}" if existing else val


class PathModifier(EnvModifier):
    """Base class for delimited path environment variable modifications."""

    _prepend: bool = False

    def execute(self, env: MutableMapping[str, str]) -> None:
        val = str(self.value) if self.value is not None else ""
        if not val:
            return
        logger.debug(f"{type(self).__name__}: {self.name}+{val}", level=3)
        existing = env.get(self.name, "")
        dirs = existing.split(self.separator) if existing else []
        norm = os.path.normpath(val)
        if self._prepend:
            dirs.insert(0, norm)
        else:
            dirs.append(norm)
        env[self.name] = self.separator.join(dirs)


class AppendPath(PathModifier):
    """Append a normalized path to a delimited path environment variable."""


class PrependPath(PathModifier):
    """Prepend a normalized path to a delimited path environment variable."""

    _prepend: bool = True


class EnvironmentModifications:
    """Ordered collection of requests to modify environment variables."""

    def __init__(
        self,
        other: Optional["EnvironmentModifications"] = None,
        traced: Optional[bool] = None,
    ) -> None:
        self.traced: bool = tracing_enabled if traced is None else bool(traced)
        self.env_modifications: List[EnvModifier] = []
        if other is not None:
            self.extend(other)

    def __iter__(self) -> Iterator[EnvModifier]:
        return iter(self.env_modifications)

    def __len__(self) -> int:
        return len(self.env_modifications)

    def __bool__(self) -> bool:
        return bool(self.env_modifications)

    def extend(self, other: "EnvironmentModifications") -> None:
        if not isinstance(other, EnvironmentModifications):
            raise TypeError("other must be an instance of EnvironmentModifications")
        self.env_modifications.extend(other.env_modifications)

    def clear(self) -> None:
        self.env_modifications = []

    def _maybe_trace(self, kwargs: Dict[str, Any]) -> None:
        if not self.traced:
            return
        stack = inspect.stack()
        try:
            frame = stack[2]
            context = (
                frame.code_context[frame.index].strip()
                if frame.code_context is not None and frame.index is not None
                else "unknown context"
            )
            kwargs.update(filename=frame.filename, lineno=frame.lineno, context=context)
        except Exception:
            kwargs.update(
                filename="unknown file", lineno="unknown line", context="unknown context"
            )
        finally:
            del stack

    def set(self, name: str, value: Any, **kwargs: Any) -> None:
        self._maybe_trace(kwargs)
        self.env_modifications.append(SetEnv(name, value, **kwargs))

    def unset(self, name: str, **kwargs: Any) -> None:
        self._maybe_trace(kwargs)
        self.env_modifications.append(UnsetEnv(name, **kwargs))

    def append_flags(self, name: str, value: Any, sep: str = " ", **kwargs: Any) -> None:
        self._maybe_trace(kwargs)
        self.env_modifications.append(AppendFlagsEnv(name, value, separator=sep, **kwargs))

    def append_path(self, name: str, path: Any, **kwargs: Any) -> None:
        self._maybe_trace(kwargs)
        self.env_modifications.append(AppendPath(name, path, **kwargs))

    def prepend_path(self, name: str, path: Any, **kwargs: Any) -> None:
        self._maybe_trace(kwargs)
        self.env_modifications.append(PrependPath(name, path, **kwargs))

    def group_by_name(self) -> Dict[str, List[EnvModifier]]:
        grouped: Dict[str, List[EnvModifier]] = collections.defaultdict(list)
        for item in self:
            grouped[item.name].append(item)
        return dict(grouped)

    def is_unset(self, name: str) -> bool:
        updates = self.group_by_name().get(name)
        return bool(updates and isinstance(updates[-1], UnsetEnv))

    def apply_modifications(self, env: Optional[MutableMapping[str, str]] = None) -> None:
        """Apply all recorded modifications in place to *env* (default: ``os.environ``)."""
        target_env: MutableMapping[str, str] = os.environ if env is None else env
        for _, actions in sorted(self.group_by_name().items()):
            for action in actions:
                action.execute(target_env)

    def shell_modifications(
        self,
        shell: str = "sh",
        explicit: bool = False,
        env: Optional[Mapping[str, str]] = None,
    ) -> str:
        """Return shell commands that apply the recorded modifications."""
        base_shell = get_compatible_base_shell(shell)
        if base_shell not in _SHELL_TEMPLATES:
            raise ValueError(f"Unsupported shell: {shell!r}")
        set_fmt, unset_fmt = _SHELL_TEMPLATES[base_shell]

        modifications = self.group_by_name()
        base_env: Dict[str, str] = dict(os.environ if env is None else env)
        new_env: Dict[str, str] = dict(base_env)

        for _, actions in sorted(modifications.items()):
            for action in actions:
                action.execute(new_env)

        if "MANPATH" in new_env and not new_env["MANPATH"].endswith(":"):
            new_env["MANPATH"] += ":"

        cmds: List[str] = []
        for name in sorted(modifications):
            new_val, old_val = new_env.get(name), base_env.get(name)
            if explicit or new_val != old_val:
                if new_val is None:
                    cmds.append(unset_fmt.format(name))
                else:
                    formatted_val = (
                        new_val
                        if (base_shell == "bat" or sys.platform == "win32")
                        else cmd_quote(new_val)
                    )
                    cmds.append(set_fmt.format(name, formatted_val))
        return "".join(cmds)

    @classmethod
    def from_sourcing_file(
        cls, filename: str, *arguments: str, **kwargs: Any
    ) -> "EnvironmentModifications":
        """Construct modifications matching the effect of sourcing *filename*."""
        logger.debug(f"EnvironmentModifications.from_sourcing_file: {filename}")
        if not os.path.isfile(filename):
            raise RuntimeError(f"Trying to source non-existing file: {filename}")

        base_env: Dict[str, str] = dict(kwargs.get("env", os.environ))
        shell: str = kwargs.get("shell") or shutil.which("bash") or "/bin/bash"
        shell_options: str = kwargs.get("shell_options", "-c")
        source_command: str = kwargs.get("source_command", "source")
        suppress_output: str = kwargs.get("suppress_output", "> /dev/null 2>&1")
        concatenate_on_success: str = kwargs.get("concatenate_on_success", "&&")
        clean: bool = bool(kwargs.get("clean", False))
        blacklist: List[str] = list(kwargs.get("blacklist") or ()) + list(
            _DEFAULT_SOURCING_BLACKLIST
        )
        whitelist: List[str] = list(kwargs.get("whitelist") or ())

        python_cmd = shutil.which("python3") or shutil.which("python") or sys.executable
        dump_code = "import os, json; print(json.dumps(dict(os.environ)))"
        dump_stmt = f"{shlex.quote(python_cmd)} -E -c {shlex.quote(dump_code)}"
        shell_prefix = shlex.split(shell) + shlex.split(shell_options)

        def _capture(target: Sequence[str]) -> Dict[str, str]:
            source_stmt = " ".join([source_command] + [shlex.quote(str(a)) for a in target])
            parts = [source_stmt] + ([suppress_output] if suppress_output else [])
            parts.extend([concatenate_on_success, dump_stmt])
            result = subprocess.run(
                shell_prefix + [" ".join(parts)],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                universal_newlines=True,
                env=base_env,
                check=True,
            )
            return _sanitize_environment(dict(json.loads(result.stdout)), blacklist, whitelist)

        return cls.from_environment_diff(
            _capture((os.devnull,)), _capture((filename,) + arguments), clean=clean
        )

    @classmethod
    def from_environment_diff(
        cls, before: Mapping[str, str], after: Mapping[str, str], clean: bool = False
    ) -> "EnvironmentModifications":
        """Construct modifications representing the transition from *before* to *after*."""
        env_mods = cls()
        before_keys, after_keys = set(before), set(after)

        for name in sorted(after_keys - before_keys):
            value = after[name]
            sep = _find_path_separator(value)
            if value and (sep or "PATH" in name):
                path_sep = sep or os.pathsep
                entries = [e for e in value.split(path_sep) if e]
                if clean:
                    entries = list(dict.fromkeys(entries))
                for entry in reversed(entries):
                    env_mods.prepend_path(name, entry, separator=path_sep)
                if entries:
                    continue
            env_mods.set(name, value)

        for name in sorted(before_keys - after_keys):
            env_mods.unset(name)

        for name in sorted(before_keys & after_keys):
            val_before, val_after = before[name], after[name]
            if val_before == val_after:
                continue
            sep = _find_path_separator(val_before, val_after)
            if sep:
                before_list = [e for e in val_before.split(sep) if e]
                after_list = [e for e in val_after.split(sep) if e]
                if clean:
                    before_list = list(dict.fromkeys(before_list))
                    after_list = list(dict.fromkeys(after_list))
                match_idx = _find_sublist(after_list, before_list)
                if match_idx is not None:
                    prepend_list = after_list[:match_idx]
                    append_list = after_list[match_idx + len(before_list) :]
                    if prepend_list or append_list:
                        for item in append_list:
                            env_mods.append_path(name, item, separator=sep)
                        for item in reversed(prepend_list):
                            env_mods.prepend_path(name, item, separator=sep)
                    elif not clean:
                        env_mods.set(name, val_after)
                    continue
            env_mods.set(name, val_after)

        return env_mods


#: Backwards-compatible alias for :class:`EnvironmentModifications`.
RambleEnvModifications = EnvironmentModifications


def _get_env_set_commands(
    var_conf: Mapping[str, Any], expander: Any, var_set: Set[str], shell: str = "sh"
) -> Tuple[List[str], Set[str]]:
    env_mods = EnvironmentModifications()
    for var, val in var_conf.items():
        expanded_var = expander.expand_var(var)
        var_set.add(expanded_var)
        env_mods.set(expanded_var, val)
    return (env_mods.shell_modifications(shell=shell, explicit=True).split("\n"), var_set)


def _get_env_unset_commands(
    var_conf: Iterable[str], expander: Any, var_set: Set[str], shell: str = "sh"
) -> Tuple[List[str], Set[str]]:
    env_mods = EnvironmentModifications()
    for var in var_conf:
        expanded_var = expander.expand_var(var)
        var_set.discard(expanded_var)
        env_mods.unset(expanded_var)
    return (env_mods.shell_modifications(shell=shell, explicit=True).split("\n"), var_set)


def _get_env_append_commands(
    var_conf: Sequence[Mapping[str, Any]], expander: Any, var_set: Set[str], shell: str = "sh"
) -> Tuple[List[str], Set[str]]:
    env_mods = EnvironmentModifications()
    defined_vars: Set[str] = set()
    for append_group in var_conf:
        sep = append_group.get("var-separator", " ")
        for group in ("vars", "paths"):
            if group in append_group:
                for var, val in append_group[group].items():
                    expanded_var = expander.expand_var(var)
                    if expanded_var not in defined_vars:
                        env_mods.set(expanded_var, f"${{{expanded_var}}}")
                        defined_vars.add(expanded_var)
                    if group == "vars":
                        env_mods.append_flags(expanded_var, val, sep=sep)
                    else:
                        env_mods.append_path(expanded_var, val)
    return (env_mods.shell_modifications(shell=shell, explicit=True).split("\n"), var_set)


def _get_env_prepend_commands(
    var_conf: Sequence[Mapping[str, Any]], expander: Any, var_set: Set[str], shell: str = "sh"
) -> Tuple[List[str], Set[str]]:
    env_mods = EnvironmentModifications()
    defined_vars: Set[str] = set()
    for prepend_group in var_conf:
        if "paths" in prepend_group:
            for var, val in prepend_group["paths"].items():
                expanded_var = expander.expand_var(var)
                if expanded_var not in defined_vars:
                    env_mods.set(expanded_var, f"${{{expanded_var}}}")
                    defined_vars.add(expanded_var)
                env_mods.prepend_path(expanded_var, val)
    return (env_mods.shell_modifications(shell=shell, explicit=True).split("\n"), var_set)


action_funcs: Dict[str, Callable[..., Tuple[List[str], Set[str]]]] = {
    "set": _get_env_set_commands,
    "unset": _get_env_unset_commands,
    "append": _get_env_append_commands,
    "prepend": _get_env_prepend_commands,
}
