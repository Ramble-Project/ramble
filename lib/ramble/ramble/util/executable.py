# Copyright 2022-2026 The Ramble Authors
#
# Licensed under the Apache License, Version 2.0 <LICENSE-APACHE or
# https://www.apache.org/licenses/LICENSE-2.0> or the MIT license
# <LICENSE-MIT or https://opensource.org/licenses/MIT>, at your
# option. This file may not be copied, modified, or distributed
# except according to those terms.

import contextlib
import copy
import os
import shlex
import shutil
import subprocess
import sys
from typing import (
    TYPE_CHECKING,
    Any,
    Dict,
    List,
    Optional,
    Sequence,
    Union,
    cast,
    overload,
)

import ramble.error
import ramble.util.colors
from ramble.util.logger import logger
from ramble.util.output_capture import OUTPUT_CAPTURE
from ramble.util.path import (
    Path,
    convert_to_platform_path,
    format_os_path,
    path_to_os_path,
    system_path_filter,
)

if TYPE_CHECKING:  # pragma: no cover
    from typing import Literal

__all__ = [
    "Executable",
    "PrefixedExecutable",
    "which_string",
    "which",
    "ProcessError",
    "CommandNotFoundError",
    "CommandExecutable",
    "CommandExecutableError",
]

_PathArg = Optional[Union[str, os.PathLike, Sequence[Union[str, os.PathLike]]]]


def _apply_env(target: Dict[str, str], source: Any) -> None:
    """Apply a dict or EnvironmentModifications-like object onto ``target``."""
    if hasattr(source, "apply_modifications"):
        source.apply_modifications(target)
    elif source:
        target.update(source)


def _resolve_stream(arg: Any, mode: str, stack: contextlib.ExitStack) -> Any:
    """Translate an ``Executable`` stream argument for ``subprocess.run``."""
    if arg in (str, str.split):
        return subprocess.PIPE
    if isinstance(arg, (str, os.PathLike)):
        path = os.fspath(arg)
        if path == os.devnull:
            return subprocess.DEVNULL
        return stack.enter_context(open(path, mode))
    return arg


class Executable:
    """Class representing a program that can be run on the command line."""

    def __init__(self, name: str):
        formatted = format_os_path(str(name), mode=Path.unix)
        self.exe: List[str] = path_to_os_path(*shlex.split(formatted))
        self.default_env: Dict[str, str] = {}
        self.returncode: Optional[int] = None

        if not self.exe:
            raise ProcessError(f"Cannot construct executable for '{name}'")

    @system_path_filter
    def add_default_arg(self, arg: str) -> None:
        """Add a default argument to the command."""
        self.exe.append(arg)

    @system_path_filter
    def add_default_env(self, key: str, value: str) -> None:
        """Set an environment variable when the command is run.

        Args:
            key: The environment variable to set
            value: The value to set it to
        """
        self.default_env[key] = value

    @property
    def command(self) -> str:
        """The command-line string (executable and default arguments)."""
        return " ".join(self.exe)

    @property
    def name(self) -> str:
        """The basename of the executable."""
        return os.path.basename(self.path)

    @property
    def path(self) -> str:
        """The path to the executable."""
        return self.exe[0]

    def copy(self) -> "Executable":
        """Return a deep copy of this executable with ``returncode`` cleared."""
        new_exec = copy.deepcopy(self)
        new_exec.returncode = None
        return new_exec

    def __call__(
        self,
        *args: Any,
        env: Optional[Any] = None,
        extra_env: Optional[Any] = None,
        fail_on_error: bool = True,
        ignore_errors: Union[int, Sequence[int]] = (),
        ignore_quotes: bool = False,
        input: Any = None,
        output: Any = None,
        error: Any = None,
        _dump_env: Optional[Dict[str, str]] = None,
    ) -> Optional[str]:
        """Run this executable in a subprocess.

        Args:
            *args: Command-line arguments to the executable to run
            env: Dict or modification object specifying the subprocess environment
            extra_env: Extra dict or modification object layered onto the environment
            fail_on_error: Raise ``ProcessError`` if the subprocess exits non-zero
            ignore_errors: Return code (or sequence of return codes) not treated as errors
            ignore_quotes: Accepted for backwards compatibility; no-op
            input: Where to read stdin from (file object, filename, or ``os.devnull``)
            output: Where to send stdout (file object, filename, ``os.devnull``,
                ``str``, or ``str.split``)
            error: Where to send stderr (same accepted values as ``output``)
            _dump_env: Optional dict populated with the effective subprocess environment
        """
        del ignore_quotes

        proc_env = os.environ.copy() if env is None else {}
        proc_env.update(self.default_env)
        if env is not None:
            _apply_env(proc_env, env)
        if extra_env is not None:
            _apply_env(proc_env, extra_env)

        if _dump_env is not None:
            _dump_env.clear()
            _dump_env.update(proc_env)

        ignored_codes: Sequence[int] = (
            (ignore_errors,) if isinstance(ignore_errors, int) else ignore_errors
        )

        if input in (str, str.split):
            raise ValueError("Cannot use `str` as input stream.")

        cmd = self.exe + [str(arg) for arg in args]
        cmd_line_string = " ".join(shlex.quote(arg) for arg in cmd)
        logger.debug(cmd_line_string)

        capture_out = output in (str, str.split)
        capture_err = error in (str, str.split)
        run_kwargs: Dict[str, Any] = {}
        if capture_out or capture_err:
            run_kwargs["encoding"] = "utf-8"
            run_kwargs["errors"] = "replace"

        with contextlib.ExitStack() as stack:
            istream = _resolve_stream(input, "rb", stack)
            ostream = _resolve_stream(output, "wb", stack)
            estream = _resolve_stream(error, "wb", stack)

            try:
                proc = subprocess.run(
                    cmd,
                    stdin=istream,
                    stdout=ostream,
                    stderr=estream,
                    env=proc_env,
                    check=False,
                    **run_kwargs,
                )
            except OSError as e:
                raise ProcessError(
                    f"{self.exe[0]}: {e.strerror}", f"Command: {cmd_line_string}"
                ) from e

        result: Optional[str] = None
        if capture_out or capture_err:
            parts: List[str] = []
            if capture_out:
                outstr = proc.stdout or ""
                parts.append(outstr)
                if output is str.split:
                    sys.stdout.write(outstr)
            if capture_err:
                errstr = proc.stderr or ""
                parts.append(errstr)
                if error is str.split:
                    sys.stderr.write(errstr)
            result = "".join(parts)

        rc = self.returncode = proc.returncode
        if fail_on_error and rc != 0 and rc not in ignored_codes:
            long_msg = cmd_line_string
            if result:
                long_msg += "\n" + result
            raise ProcessError(f"Command exited with status {rc}:", long_msg)

        return result

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, Executable):
            return NotImplemented
        return self.exe == other.exe

    def __hash__(self) -> int:
        return hash((Executable,) + tuple(self.exe))

    def __repr__(self) -> str:
        return f"<exe: {self.exe}>"

    def __str__(self) -> str:
        return " ".join(self.exe)


class PrefixedExecutable(Executable):
    """A version of ``Executable`` that allows command prefixes to be added."""

    @system_path_filter
    def add_default_prefix(self, prefix: Optional[str]) -> None:
        """Add a prefixed arg / cmd to the command."""
        if prefix is not None:
            for part in reversed(shlex.split(prefix)):
                self.exe.insert(0, part)

    def copy(self) -> "PrefixedExecutable":
        """Return a deep copy of this prefixed executable with ``returncode`` cleared."""
        return cast(PrefixedExecutable, super().copy())


@overload
def which_string(*args: str, path: _PathArg = ..., required: "Literal[True]") -> str:
    pass  # pragma: no cover


@overload
def which_string(*args: str, path: _PathArg = ..., required: bool = ...) -> Optional[str]:
    pass  # pragma: no cover


def which_string(
    *args: str,
    path: _PathArg = None,
    required: bool = False,
) -> Optional[str]:
    """Like ``which()``, but return a string instead of an ``Executable``."""
    search_path: Optional[str]
    if path is None:
        search_path = None
    elif isinstance(path, (str, os.PathLike)):
        search_path = convert_to_platform_path(os.fspath(path))
    else:
        search_path = os.pathsep.join(
            convert_to_platform_path(os.fspath(d) if isinstance(d, os.PathLike) else str(d))
            for d in path
        )

    for name in path_to_os_path(*args):
        exe = shutil.which(name, path=search_path)
        if exe:
            return os.path.abspath(exe) if os.path.sep in name else exe

    if required:
        req_name = args[0] if args else ""
        raise CommandNotFoundError(f"ramble requires '{req_name}'. Make sure it is in your path.")

    return None


@overload
def which(*args: str, path: _PathArg = ..., required: "Literal[True]") -> PrefixedExecutable:
    pass  # pragma: no cover


@overload
def which(*args: str, path: _PathArg = ..., required: bool = ...) -> Optional[PrefixedExecutable]:
    pass  # pragma: no cover


def which(
    *args: str,
    path: _PathArg = None,
    required: bool = False,
) -> Optional[PrefixedExecutable]:
    """Finds an executable in the path like command-line which.

    If given multiple executables, returns the first one that is found.
    If no executables are found, returns None.

    Args:
        *args: One or more executables to search for
        path: The path (string, PathLike, or sequence of directories) to search.
            Defaults to ``PATH``.
        required: If set to True, raise ``CommandNotFoundError`` if not found.

    Returns:
        The first executable that is found in the path, or ``None``.
    """
    exe = which_string(*args, path=path, required=required)
    return PrefixedExecutable(shlex.quote(exe)) if exe else None


class ProcessError(ramble.error.RambleError):
    """ProcessErrors are raised when Executables exit with an error code."""


class CommandNotFoundError(ramble.error.RambleError):
    """Raised when ``which()`` can't find a required executable."""


class CommandExecutable:
    """CommandExecutable class
    This class is used to represent internal executables in Ramble.

    These executables are portions of an experiment definition. They are
    generally used to group one or more commands together into an executable
    name.
    """

    def __init__(
        self,
        name: str,
        template: Union[str, List[str]],
        use_mpi: bool = False,
        mpi: bool = False,
        variables: Optional[Dict[str, Any]] = None,
        redirect: str = "{log_file}",
        output_capture: OUTPUT_CAPTURE = OUTPUT_CAPTURE.DEFAULT,
        run_in_background: bool = False,
        allow_extension: bool = False,
        when: Optional[List[str]] = None,
        **kwargs: Any,
    ):
        """Create a CommandExecutable instance

        Args:
        - template: Either a string, or a list of strings representing
                    independent commands within this executable
        - use_mpi: Boolean value for if MPI should be applied to each
                   portion of this executable's template
        - mpi: Same as use_mpi
        - variables (dict or None): dictionary of variable definitions
                                   to use for this executable only
        - redirect: File to redirect output of template into
        - output_capture: Operator to use when capturing output
        - run_in_background: If true, run the command in background
        """

        if variables is None:
            variables = {}
        if isinstance(template, str):
            self.template = [template]
        elif isinstance(template, list):
            self.template = template.copy()
        else:
            raise CommandExecutableError(
                "Command executable is given an " f"invalid template type of {type(template)}"
            )

        self.name = name
        self.mpi = use_mpi or mpi
        self.redirect = redirect
        self.output_capture = output_capture
        self.run_in_background = run_in_background
        self.variables = variables.copy()
        self.allow_extension = allow_extension
        self.when = when.copy() if when else []

    def copy(self) -> "CommandExecutable":
        """Replicate a CommandExecutable instance"""
        new_inst = type(self)(
            self.name,
            self.template,
            mpi=self.mpi,
            redirect=self.redirect,
            variables=self.variables,
            output_capture=self.output_capture,
            run_in_background=self.run_in_background,
            when=self.when,
        )
        return new_inst

    def __str__(self) -> str:
        """String representation of CommandExecutable instance"""

        color_name = ramble.util.colors.section_title(self.name)
        attrs = ["mpi", "variables", "redirect", "output_capture", "run_in_background", "when"]
        self_str = f"{color_name}:\n"
        self_str += f"    {ramble.util.colors.nested_1('template')}:\n"
        for temp in self.template:
            self_str += f"    - {temp}:\n"
        for attr in attrs:
            color_attr = ramble.util.colors.nested_1(attr)
            self_str += f"    {color_attr}: {getattr(self, attr)}\n"

        return self_str

    def __eq__(self, cmp) -> bool:
        attrs = [
            "name",
            "mpi",
            "redirect",
            "output_capture",
            "run_in_background",
            "variables",
            "allow_extension",
            "template",
            "when",
        ]

        if cmp is None:
            return False

        for attr in attrs:
            self_val = getattr(self, attr, None)
            cmp_val = getattr(cmp, attr, None)
            if self_val != cmp_val:
                return False
        return True


class CommandExecutableError(ramble.error.RambleError):
    """Class for errors when using command executable classes"""
