# Copyright 2022-2026 The Ramble Authors
#
# Licensed under the Apache License, Version 2.0 <LICENSE-APACHE or
# https://www.apache.org/licenses/LICENSE-2.0> or the MIT license
# <LICENSE-MIT or https://opensource.org/licenses/MIT>, at your
# option. This file may not be copied, modified, or distributed
# except according to those terms.


import io
import re
import textwrap
from typing import Any, Iterable, Optional

_WHITESPACE_RE = re.compile(r"\s+")


def format_doc(doc_str, **kwargs):
    """Wrap doc string at 72 characters and format nicely"""
    if not doc_str:
        return ""
    indent = kwargs.get("indent", 0)
    doc = _WHITESPACE_RE.sub(" ", doc_str)
    lines = textwrap.wrap(doc, 72)
    results = io.StringIO()
    for line in lines:
        results.write((" " * indent) + line + "\n")
    return results.getvalue()


def when_order(when: str):
    """Sort 'when' conditions consistently when unpacking from sets or lists"""

    if not when:
        return (3, when)  # Handle empty strings

    first_char = when[0]

    if first_char.isalpha():
        priority = 0
    elif first_char == "+":
        priority = 1
    elif first_char == "~":
        priority = 2
    else:
        priority = 3  # For any other characters

    return (priority, when)


def comma_list(sequence: Iterable[Any], article: str = "") -> str:
    """Join items with commas, using an Oxford comma and optional conjunction."""
    items = [str(item) for item in sequence]
    if not items:
        return ""
    if len(items) == 1:
        return items[0]

    prefix = ", ".join(items[:-1])
    if len(items) > 2:
        prefix += ","
    conjunction = f" {article} " if article else " "
    return f"{prefix}{conjunction}{items[-1]}"


def comma_and(sequence: Iterable[Any]) -> str:
    """Join items with commas and a final ``'and'``."""
    return comma_list(sequence, article="and")


def plural(
    n: int,
    singular: str,
    plural_form: Optional[str] = None,
    show_n: bool = True,
) -> str:
    """Pluralize ``singular`` when ``n != 1``.

    Args:
        n: Count of items.
        singular: Singular form of the noun.
        plural_form: Optional explicit plural form when not ``singular + "s"``.
        show_n: Whether to prefix the returned string with ``n``.

    Returns:
        Formatted count/noun string (e.g. ``"1 workspace"``, ``"2 workspaces"``).
    """
    prefix = f"{n} " if show_n else ""
    if n == 1:
        word = singular
    elif plural_form is not None:
        word = plural_form
    else:
        word = f"{singular}s"
    return f"{prefix}{word}"
