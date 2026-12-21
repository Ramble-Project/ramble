# Copyright 2022-2026 The Ramble Authors
#
# Licensed under the Apache License, Version 2.0 <LICENSE-APACHE or
# https://www.apache.org/licenses/LICENSE-2.0> or the MIT license
# <LICENSE-MIT or https://opensource.org/licenses/MIT>, at your
# option. This file may not be copied, modified, or distributed
# except according to those terms.

from typing import Any, Dict, List, Optional, Tuple, Union


def list_str_to_list(in_str: str) -> Union[str, list]:
    """Convert a comma delimited list as a string into a python list

    Args:
        in_str (str): Input string, comma delimited list of values

    Returns:
        (list) Each value from input string is a separate entry in the list.

    """
    if "[" not in in_str and "]" not in in_str:
        return in_str

    temp = in_str.replace("[", "").replace("]", "")
    out_value = [strip_quotes(part) for part in temp.split(",")]
    return out_value


def _scan_top_level(text: str, sep: Optional[str] = None) -> Tuple[List[int], Optional[int]]:
    """Scan text while respecting quotes and nested ``{}``/``[]``.

    Performs three tasks in a single pass:
      1. Validates that all quotes, ``{}``, and ``[]`` are balanced (raises
         ``ValueError`` otherwise).
      2. Records the index where the first opening delimiter closes.
      3. When ``sep`` is given, collects indices of top-level occurrences of
         ``sep`` (outside quotes and nested delimiters, skipping ``::`` when
         ``sep == ":"``).

    Args:
        text: Input string to scan.
        sep: Optional single-character top-level separator to locate (e.g.
            ``","`` or ``":"``).

    Returns:
        Tuple of ``(sep_positions, first_close_idx)``:
          - ``sep_positions``: Indices of top-level ``sep`` matches (``[]`` if
            ``sep`` is ``None``).
          - ``first_close_idx``: Index where the first opening ``{`` or ``[``
            closes, or ``None`` if no delimiters appear.
    """
    closers = {"}": "{", "]": "["}
    stack: List[str] = []
    quote: Optional[str] = None
    sep_positions: List[int] = []
    first_close_idx: Optional[int] = None
    i = 0
    n = len(text)

    while i < n:
        ch = text[i]
        if quote is not None:
            if ch == "\\" and i + 1 < n:
                i += 2
                continue
            if ch == quote:
                quote = None
        # Only start a quoted token at a boundary so apostrophes like "don't" stay literal
        elif ch in ("'", '"') and (i == 0 or text[i - 1].isspace() or text[i - 1] in "{[:,"):
            quote = ch
        elif ch in "{[":
            stack.append(ch)
        elif ch in closers:
            if not stack or stack[-1] != closers[ch]:
                raise ValueError(f"Unbalanced {ch!r} in {text!r}.")
            stack.pop()
            if not stack and first_close_idx is None:
                first_close_idx = i
        elif not stack and sep and ch == sep:
            # Skip Ramble's '::' namespace separator when searching for single ':'
            if sep == ":" and i + 1 < n and text[i + 1] == ":":
                i += 2
                continue
            sep_positions.append(i)
        i += 1

    if quote is not None:
        raise ValueError(f"Unclosed quote in {text!r}.")
    if stack:
        raise ValueError(f"Unbalanced {stack[-1]!r} in {text!r}.")
    return sep_positions, first_close_idx


def _split_top_level(text: str, sep: str) -> List[str]:
    """Split text on top-level occurrences of sep and strip whitespace from each part.

    Ignores separators inside quotes or nested ``{}``/``[]``.
    """
    positions, _ = _scan_top_level(text, sep)
    # Pad with sentinel indices (-1 and len(text)) so every slice uses the same formula
    bounds = [-1] + positions + [len(text)]
    return [text[bounds[j] + 1 : bounds[j + 1]].strip() for j in range(len(bounds) - 1)]


def _parse_dict_value(raw: str) -> Any:
    """Parse a single dict or list value into a nested dict, list, or string."""
    stripped = raw.strip()
    if stripped.startswith("{") and stripped.endswith("}"):
        return dict_str_to_dict(stripped)
    if stripped.startswith("[") and stripped.endswith("]"):
        # Only parse as a list when the opening '[' matches the final ']'
        _, close_idx = _scan_top_level(stripped)
        if close_idx == len(stripped) - 1:
            inner = stripped[1:-1].strip()
            if not inner:
                return []
            items = _split_top_level(inner, ",")
            if any(not item for item in items):
                raise ValueError(f"Empty list item in {raw!r}.")
            return [_parse_dict_value(item) for item in items]
    return strip_quotes(stripped)


def dict_str_to_dict(in_str: str) -> Union[str, Dict[str, Any]]:
    """Convert a brace-delimited key:value string into a Python dict.

    Supports nested dicts and list values, while preserving Ramble variable
    references as strings. For example:
      - '{a:{b:c},d:[1,2]}' -> {'a': {'b': 'c'}, 'd': ['1', '2']}
      - '{path:{var},mode:fast}' -> {'path': '{var}', 'mode': 'fast'}
      - '{var}' or '{a}:{b}' -> returned unchanged as a string
    """
    stripped = in_str.strip()
    if not (stripped.startswith("{") and stripped.endswith("}")):
        return in_str

    # Preserve multi-block strings like '{a}:{b}' where the opening '{' closes early
    _, close_idx = _scan_top_level(stripped)
    if close_idx != len(stripped) - 1:
        return in_str

    inner = stripped[1:-1].strip()
    if not inner:
        return {}

    parts = _split_top_level(inner, ",")
    colons = [_scan_top_level(part, ":")[0] for part in parts]
    # No top-level single ':' in any entry -> Ramble '{var}' or '{app::var}'
    if all(not pos for pos in colons):
        return in_str

    out_dict: Dict[str, Any] = {}
    for part, colon_pos in zip(parts, colons):
        if not colon_pos:
            raise ValueError(f"Invalid dict entry {part!r} in {in_str!r}. Expected 'key:value'.")
        idx = colon_pos[0]
        key = strip_quotes(part[:idx])
        if not key:
            raise ValueError(f"Empty key in dict entry {part!r} of {in_str!r}.")
        out_dict[key] = _parse_dict_value(part[idx + 1 :])

    return out_dict


def strip_quotes(in_str: str) -> str:
    """Remove quotes from a string if present."""
    # Strip whitespace
    in_str = in_str.strip()
    if len(in_str) >= 2:
        if in_str.startswith(("'", '"')) and in_str.endswith(in_str[0]):
            return in_str[1:-1]
    return in_str


def canonical_none(maybe_none: Any) -> Optional[Any]:
    """Convert a small set of "none-looking" inputs to None"""
    if maybe_none == "":
        return None
    if isinstance(maybe_none, str) and maybe_none.lower() == "none":
        return None
    return maybe_none


def convert_to_number(val: Any) -> Any:
    "Convert (in order of preference) to int, or float, or simply return itself"
    if not isinstance(val, str):
        return val
    try:
        f_val = float(val)
        if f_val.is_integer():
            return int(f_val)
        return f_val
    except ValueError:
        return val
