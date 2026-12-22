# Copyright 2022-2026 The Ramble Authors
#
# Licensed under the Apache License, Version 2.0 <LICENSE-APACHE or
# https://www.apache.org/licenses/LICENSE-2.0> or the MIT license
# <LICENSE-MIT or https://opensource.org/licenses/MIT>, at your
# option. This file may not be copied, modified, or distributed
# except according to those terms.

import pytest

from ramble.util.pattern import Args, Bunch, Composite, Delegate


class _Item:
    def __init__(self, label):
        self.label = label
        self.calls = []

    def run(self, x, factor=1):
        result = f"{self.label}:{x * factor}"
        self.calls.append((x, factor))
        return result


def test_delegate():
    items = [_Item("a"), _Item("b")]
    delegate = Delegate("run", items)

    results = delegate(3, factor=2)
    assert results == ["a:6", "b:6"]
    assert items[0].calls == [(3, 2)]
    assert items[1].calls == [(3, 2)]


def test_composite():
    comp = Composite(["run"])
    a = _Item("a")
    b = _Item("b")
    comp.append(a)
    comp.append(b)

    assert comp.fns_to_delegate == {"run"}
    assert len(comp) == 2
    assert comp[0] is a
    assert comp.run(4, factor=3) == ["a:12", "b:12"]

    with pytest.raises(
        AttributeError, match="'Composite' object has no attribute 'not_delegated'"
    ):
        _ = comp.not_delegated


def test_composite_accepts_single_use_iterator():
    comp = Composite(name for name in ["run"])
    comp.append(_Item("a"))

    assert comp.run(2) == ["a:2"]
    assert comp.run(3, factor=4) == ["a:12"]


def test_composite_uninitialized_getattr():
    comp = Composite.__new__(Composite)

    with pytest.raises(AttributeError, match="'Composite' object has no attribute 'run'"):
        _ = comp.run

    with pytest.raises(
        AttributeError, match="'Composite' object has no attribute 'fns_to_delegate'"
    ):
        _ = comp.fns_to_delegate


def test_bunch():
    b = Bunch(alpha=1, beta="two")
    assert b.alpha == 1
    assert b.beta == "two"


def test_args():
    args = Args("-v", "--verbose", action="store_true", help="enable verbose output")
    assert isinstance(args, Bunch)
    assert args.flags == ("-v", "--verbose")
    assert args.kwargs == {"action": "store_true", "help": "enable verbose output"}
