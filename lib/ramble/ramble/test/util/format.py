# Copyright 2022-2026 The Ramble Authors
#
# Licensed under the Apache License, Version 2.0 <LICENSE-APACHE or
# https://www.apache.org/licenses/LICENSE-2.0> or the MIT license
# <LICENSE-MIT or https://opensource.org/licenses/MIT>, at your
# option. This file may not be copied, modified, or distributed
# except according to those terms.

import pytest

from ramble.util import format


@pytest.mark.parametrize(
    "doc_str, kwargs, expected",
    [
        ("", {}, ""),
        (None, {}, ""),
        (
            "This is a short docstring.",
            {"indent": 4},
            "    This is a short docstring.\n",
        ),
        (
            "This  is   a\tdocstring\nwith    extra whitespace.",
            {},
            "This is a docstring with extra whitespace.\n",
        ),
        (
            "This is a very long docstring that should definitely be wrapped "
            "because it exceeds the seventy-two character limit for a single line.",
            {"indent": 2},
            "  This is a very long docstring that should definitely be wrapped because\n"
            "  it exceeds the seventy-two character limit for a single line.\n",
        ),
    ],
)
def test_format_doc(doc_str, kwargs, expected):
    """Test the format_doc function with various inputs."""
    assert format.format_doc(doc_str, **kwargs) == expected


@pytest.mark.parametrize(
    "items, article, expected",
    [
        ([], "and", ""),
        (["a"], "and", "a"),
        (["a", "b"], "and", "a and b"),
        (["a", "b", "c"], "and", "a, b, and c"),
        (["a", "b"], "", "a, b"),
        (["a", "b", "c"], "", "a, b, c"),
        ((1, 2, 3), "or", "1, 2, or 3"),
    ],
)
def test_comma_list(items, article, expected):
    assert format.comma_list(items, article=article) == expected


@pytest.mark.parametrize(
    "items, expected",
    [
        ([], ""),
        (["ws1"], "ws1"),
        (["ws1", "ws2"], "ws1 and ws2"),
        (["ws1", "ws2", "ws3"], "ws1, ws2, and ws3"),
    ],
)
def test_comma_and(items, expected):
    assert format.comma_and(items) == expected


@pytest.mark.parametrize(
    "n, singular, kwargs, expected",
    [
        (0, "workspace", {}, "0 workspaces"),
        (1, "workspace", {}, "1 workspace"),
        (2, "workspace", {}, "2 workspaces"),
        (1, "workspace", {"show_n": False}, "workspace"),
        (3, "workspace", {"show_n": False}, "workspaces"),
        (1, "child", {"plural_form": "children"}, "1 child"),
        (2, "child", {"plural_form": "children"}, "2 children"),
    ],
)
def test_plural(n, singular, kwargs, expected):
    assert format.plural(n, singular, **kwargs) == expected
