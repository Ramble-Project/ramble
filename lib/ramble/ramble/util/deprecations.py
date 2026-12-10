# Copyright 2022-2026 The Ramble Authors
#
# Licensed under the Apache License, Version 2.0 <LICENSE-APACHE or
# https://www.apache.org/licenses/LICENSE-2.0> or the MIT license
# <LICENSE-MIT or https://opensource.org/licenses/MIT>, at your
# option. This file may not be copied, modified, or distributed
# except according to those terms.

"""Utilities for evaluating, formatting, and emitting deprecation warnings."""

import contextlib
import warnings
from typing import Any, Callable, Dict, Iterator, List, Optional, Set, Tuple, Union

from packaging import version as pkg_version

import ramble
from ramble.util.logger import logger

_warned_context_stack: List[Set[Any]] = []


@contextlib.contextmanager
def deprecation_warning_context() -> Iterator[Set[Any]]:
    """Context manager scoping deprecation warning deduplication to a single command."""
    warned_set: Set[Any] = set()
    _warned_context_stack.append(warned_set)
    try:
        yield warned_set
    finally:
        _warned_context_stack.pop()


def get_active_warned_set(fallback_owner: Any = None) -> Optional[Set[Any]]:
    """Return the active set used to deduplicate deprecation warnings.

    Prefers the command-level context set when executing inside
    :func:`deprecation_warning_context`, falling back to a
    ``_warned_deprecations`` attribute on ``fallback_owner`` (such as an
    ``ExperimentSet``) when called outside a CLI command.
    """
    if _warned_context_stack:
        return _warned_context_stack[-1]

    if fallback_owner is not None:
        warned = getattr(fallback_owner, "_warned_deprecations", None)
        if warned is None:
            warned = set()
            fallback_owner._warned_deprecations = warned
        return warned

    return None


def evaluate_deprecation_status(
    deprecated_in: Optional[Union[str, pkg_version.Version]],
    removed_in: Optional[Union[str, pkg_version.Version]],
    current_version: Optional[str] = None,
) -> Tuple[bool, bool]:
    """Evaluate whether a deprecation is active or past its removal version.

    Args:
        deprecated_in: Version string (or parsed ``packaging.version.Version``) when
            deprecation begins, or ``None`` for immediate deprecation.
        removed_in: Version string (or parsed ``packaging.version.Version``) when the
            deprecated object/feature should be removed, or ``None`` if no removal
            version is scheduled.
        current_version: Version string to evaluate against. Defaults to
            ``ramble.ramble_version``.

    Returns:
        Tuple[bool, bool]: ``(is_deprecated, is_unsupported)``.
    """
    if deprecated_in is None and removed_in is None:
        return True, False

    ver_str = str(ramble.ramble_version) if current_version is None else str(current_version)
    try:
        cur_ver = pkg_version.Version(ver_str)
    except pkg_version.InvalidVersion:
        logger.debug(
            f"Unable to parse current version '{ver_str}' while evaluating deprecation status."
        )
        return False, False

    if removed_in is not None:
        try:
            rem_ver = (
                removed_in
                if isinstance(removed_in, pkg_version.Version)
                else pkg_version.Version(removed_in)
            )
            if cur_ver >= rem_ver:
                return False, True
        except pkg_version.InvalidVersion:
            logger.debug(
                f"Unable to parse removed_in version '{removed_in}' "
                "while evaluating deprecation status."
            )

    if deprecated_in is not None:
        try:
            dep_ver = (
                deprecated_in
                if isinstance(deprecated_in, pkg_version.Version)
                else pkg_version.Version(deprecated_in)
            )
            if cur_ver >= dep_ver:
                return True, False
            return False, False
        except pkg_version.InvalidVersion:
            logger.debug(
                f"Unable to parse deprecated_in version '{deprecated_in}' "
                "while evaluating deprecation status."
            )
            return False, False

    return True, False


def emit_python_deprecation_warning(
    subject: str,
    deprecated_in: Optional[str] = None,
    removed_in: Optional[str] = None,
    details: str = "",
    is_unsupported: bool = False,
    stacklevel: int = 3,
) -> None:
    """Emit a ``deprecation.DeprecatedWarning`` or ``UnsupportedWarning`` via ``warnings``."""
    import deprecation

    warning_cls = (
        deprecation.UnsupportedWarning if is_unsupported else deprecation.DeprecatedWarning
    )
    warning = warning_cls(subject, deprecated_in, removed_in, details)
    warnings.warn(warning, stacklevel=stacklevel)


def _format_deprecation_text(
    subject: str,
    deprecated_in: Optional[str] = None,
    removed_in: Optional[str] = None,
    replacement: Optional[str] = None,
    details: Optional[str] = None,
) -> str:
    if deprecated_in and removed_in:
        text = (
            f"{subject} is deprecated as of v{deprecated_in} "
            f"and will be removed in v{removed_in}."
        )
    elif deprecated_in:
        text = f"{subject} is deprecated as of v{deprecated_in}."
    else:
        text = f"{subject} is deprecated."

    if replacement:
        text += f" Please use '{replacement}' instead."

    if details:
        text += f" {details}"

    return text


def _emit_deduplicated_deprecation(
    dedup_key: Tuple[Any, ...],
    py_subject: str,
    user_msg_builder: Callable[[], str],
    deprecated_in: Optional[str] = None,
    removed_in: Optional[str] = None,
    details: str = "",
    is_unsupported: bool = False,
    warn_user: bool = True,
    warned_set: Optional[Set[Any]] = None,
    stacklevel: int = 4,
) -> None:
    py_key = ("py", dedup_key)
    if warned_set is None or py_key not in warned_set:
        if warned_set is not None:
            warned_set.add(py_key)
        emit_python_deprecation_warning(
            subject=py_subject,
            deprecated_in=deprecated_in,
            removed_in=removed_in,
            details=details,
            is_unsupported=is_unsupported,
            stacklevel=stacklevel + 1,
        )

    if warn_user:
        user_key = ("user", dedup_key)
        if warned_set is None or user_key not in warned_set:
            if warned_set is not None:
                warned_set.add(user_key)
            logger.warn(user_msg_builder())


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
        deprecated_in_ver = (
            pkg_version.Version(deprecated_in) if deprecated_in is not None else None
        )
        removed_in_ver = pkg_version.Version(removed_in) if removed_in is not None else None
        if (
            deprecated_in_ver is not None
            and removed_in_ver is not None
            and removed_in_ver < deprecated_in_ver
        ):
            raise ValueError(
                f"removed_in ({removed_in}) cannot be earlier than "
                f"deprecated_in ({deprecated_in})"
            )
        self.replacement = replacement
        self.deprecated_in = deprecated_in
        self.removed_in = removed_in
        self.details = details
        self._deprecated_in_ver = deprecated_in_ver
        self._removed_in_ver = removed_in_ver

    def warn(
        self,
        directive_name: str,
        arg_name: str,
        current_version: Optional[str] = None,
        stacklevel: int = 3,
        warn_user: bool = True,
        warned_set: Optional[Set[Any]] = None,
    ) -> bool:
        """Emit Python and user-facing warnings for an active deprecated argument.

        Emits a ``deprecation.DeprecatedWarning`` (or
        ``deprecation.UnsupportedWarning`` once ``removed_in`` is reached)
        via :func:`warnings.warn`, and logs a user-facing warning via
        ``logger.warn`` when ``warn_user`` is True. Deduplicates emissions per
        unique deprecation using ``warned_set`` when supplied.

        Returns:
            bool: True if the deprecation is active/unsupported at the current
            version, False otherwise.
        """
        is_deprecated, is_unsupported = evaluate_deprecation_status(
            deprecated_in=self._deprecated_in_ver,
            removed_in=self._removed_in_ver,
            current_version=current_version,
        )
        if not (is_deprecated or is_unsupported):
            return False

        details = self.details
        if not details:
            if self.replacement is not None:
                details = f"Use '{self.replacement}' instead."
            else:
                details = "It has no replacement and will be removed."

        subject = f"Directive '{directive_name}' argument '{arg_name}'"
        dedup_key = (
            "directive_arg",
            directive_name,
            arg_name,
            self.deprecated_in,
            self.removed_in,
            self.replacement,
            self.details,
        )
        _emit_deduplicated_deprecation(
            dedup_key=dedup_key,
            py_subject=subject,
            user_msg_builder=lambda: _format_deprecation_text(
                subject=subject,
                deprecated_in=self.deprecated_in,
                removed_in=self.removed_in,
                details=details,
            ),
            deprecated_in=self.deprecated_in,
            removed_in=self.removed_in,
            details=details,
            is_unsupported=is_unsupported,
            warn_user=warn_user,
            warned_set=warned_set,
            stacklevel=stacklevel + 1,
        )
        return True


def format_deprecation_message(
    obj_name: str,
    obj_type: str,
    deprecation_entry: Dict[str, Any],
    expanded_msg: Optional[str] = None,
) -> str:
    """Format a user-facing deprecation warning message."""
    obj_type_str = obj_type.replace("_", " ") if obj_type else "object"
    when_list = deprecation_entry.get("when") or []
    deprecated_in = deprecation_entry.get("deprecated_in")
    removed_in = deprecation_entry.get("removed_in")
    replacement = deprecation_entry.get("replacement")
    msg = expanded_msg if expanded_msg is not None else deprecation_entry.get("message")

    subject = f"The '{obj_name}' {obj_type_str}"
    if when_list:
        subject += f" (when {', '.join(when_list)})"

    return _format_deprecation_text(
        subject=subject,
        deprecated_in=deprecated_in,
        removed_in=removed_in,
        replacement=replacement,
        details=msg,
    )


def format_deprecation_summary(deprecation_entry: Dict[str, Any]) -> str:
    """Format a concise one-line summary for ``ramble info`` non-verbose output."""
    deprecated_in = deprecation_entry.get("deprecated_in")
    removed_in = deprecation_entry.get("removed_in")
    replacement = deprecation_entry.get("replacement")
    msg = deprecation_entry.get("message")
    when_list = deprecation_entry.get("when") or []

    parts = [f"deprecated in {deprecated_in}" if deprecated_in else "deprecated"]
    if removed_in:
        parts.append(f"removed in {removed_in}")

    summary = ", ".join(parts)
    if replacement:
        summary += f" (replacement: {replacement})"
    if msg:
        summary += f" - {msg}"
    if when_list:
        summary = f"when {', '.join(when_list)}: {summary}"

    return summary


def emit_deprecation_warning(
    obj_name: str,
    obj_type: str,
    deprecation_entry: Dict[str, Any],
    expanded_msg: Optional[str] = None,
    warn_user: bool = True,
    warned_set: Optional[Set[Any]] = None,
    current_version: Optional[str] = None,
) -> bool:
    """Emit Python and user-facing warnings for an active deprecation entry.

    Emits a ``deprecation.DeprecatedWarning`` (or
    ``deprecation.UnsupportedWarning`` once ``removed_in`` is reached)
    via :func:`warnings.warn` so ``@deprecation.fail_if_not_removed`` catches
    expired deprecations, and logs a user-facing warning via ``logger.warn``
    when ``warn_user`` is True. Deduplicates emissions per unique deprecation
    using ``warned_set`` when supplied.

    Returns:
        bool: True if the deprecation is active/unsupported at the current
        version, False otherwise.
    """
    deprecated_in = deprecation_entry.get("deprecated_in")
    removed_in = deprecation_entry.get("removed_in")
    replacement = deprecation_entry.get("replacement")
    raw_msg = deprecation_entry.get("message")
    msg = expanded_msg if expanded_msg is not None else raw_msg
    when_list = deprecation_entry.get("when") or []

    is_deprecated, is_unsupported = evaluate_deprecation_status(
        deprecated_in=deprecated_in,
        removed_in=removed_in,
        current_version=current_version,
    )
    if not (is_deprecated or is_unsupported):
        return False

    dedup_key = (
        obj_type,
        obj_name,
        frozenset(when_list),
        deprecated_in,
        removed_in,
        replacement,
        raw_msg,
    )

    obj_type_str = obj_type.replace("_", " ") if obj_type else "object"
    target_desc = f"{obj_type_str} '{obj_name}'"
    if when_list:
        target_desc += f" (when {', '.join(when_list)})"

    details_parts = []
    if replacement:
        details_parts.append(f"Please use '{replacement}' instead.")
    if msg:
        details_parts.append(msg)
    details = " ".join(details_parts)

    _emit_deduplicated_deprecation(
        dedup_key=dedup_key,
        py_subject=target_desc,
        user_msg_builder=lambda: format_deprecation_message(
            obj_name=obj_name,
            obj_type=obj_type,
            deprecation_entry=deprecation_entry,
            expanded_msg=expanded_msg,
        ),
        deprecated_in=deprecated_in,
        removed_in=removed_in,
        details=details,
        is_unsupported=is_unsupported,
        warn_user=warn_user,
        warned_set=warned_set,
        stacklevel=4,
    )

    return True
