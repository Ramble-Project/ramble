# Copyright 2022-2026 The Ramble Authors
#
# Licensed under the Apache License, Version 2.0 <LICENSE-APACHE or
# https://www.apache.org/licenses/LICENSE-2.0> or the MIT license
# <LICENSE-MIT or https://opensource.org/licenses/MIT>, at your
# option. This file may not be copied, modified, or distributed
# except according to those terms.

import pytest

from ramble.util import conversions


@pytest.mark.parametrize(
    "input,expect",
    [
        ("not-a-list", "not-a-list"),
        ("[1,2, 3, a, b, c]", ["1", "2", "3", "a", "b", "c"]),
    ],
)
def test_list_str_to_list(input, expect):
    assert conversions.list_str_to_list(input) == expect


@pytest.mark.parametrize(
    "input,expect",
    [
        ("not-a-dict", "not-a-dict"),
        ("{execute_experiment}", "{execute_experiment}"),
        ("{a}:{b}", "{a}:{b}"),
        ("{a:1}:{b:2}", "{a:1}:{b:2}"),
        ("{app::var}", "{app::var}"),
        ('"{n_nodes:04d}"', '"{n_nodes:04d}"'),
        ("{foo:bar", "{foo:bar"),
        ("{}", {}),
        ("{foo:bar,baz:blah}", {"foo": "bar", "baz": "blah"}),
        ("{foo: bar, baz: blah}", {"foo": "bar", "baz": "blah"}),
        ("{foo:}", {"foo": ""}),
        ("{'foo':'bar',\"baz\":\"blah\"}", {"foo": "bar", "baz": "blah"}),
        ("{url:https://a:80,mode:fast}", {"url": "https://a:80", "mode": "fast"}),
    ],
)
def test_dict_str_to_dict(input, expect):
    assert conversions.dict_str_to_dict(input) == expect


@pytest.mark.parametrize(
    "bad_input",
    [
        "{foo:bar,missing_colon}",
        "{:bar}",
        "{foo:bar,}",
        "{a:{b:c}}",
        "{foo:{bar}",
        "{foo:bar}}",
    ],
)
def test_dict_str_to_dict_errors(bad_input):
    with pytest.raises(ValueError):
        conversions.dict_str_to_dict(bad_input)


@pytest.mark.parametrize(
    "input,expect",
    [
        (None, None),
        ("none", None),
        ("None", None),
        ("", None),
        ("other", "other"),
    ],
)
def test_canonical_none(input, expect):
    assert conversions.canonical_none(input) == expect


@pytest.mark.parametrize(
    "input,expect",
    [
        (None, None),
        ("foo", "foo"),
        (1, 1),
        (-1.2, -1.2),
        ("-1.2", -1.2),
        ("-10", -10),
        ("1.0", 1),
    ],
)
def test_convert_to_number(input, expect):
    assert conversions.convert_to_number(input) == expect
