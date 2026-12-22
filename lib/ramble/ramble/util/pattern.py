# Copyright 2022-2026 The Ramble Authors
#
# Licensed under the Apache License, Version 2.0 <LICENSE-APACHE or
# https://www.apache.org/licenses/LICENSE-2.0> or the MIT license
# <LICENSE-MIT or https://opensource.org/licenses/MIT>, at your
# option. This file may not be copied, modified, or distributed
# except according to those terms.

from typing import Any, Dict, Iterable, List, Tuple


class Delegate:
    def __init__(self, name: str, container: Iterable[Any]) -> None:
        self.name = name
        self.container = container

    def __call__(self, *args: Any, **kwargs: Any) -> List[Any]:
        return [getattr(item, self.name)(*args, **kwargs) for item in self.container]


class Composite(list):
    def __init__(self, fns_to_delegate: Iterable[str]) -> None:
        super().__init__()
        self.fns_to_delegate = fns_to_delegate

    def __getattr__(self, name: str) -> Any:
        if name != "fns_to_delegate" and name in self.fns_to_delegate:
            return Delegate(name, self)
        else:
            return self.__getattribute__(name)


class Bunch:
    """Carries a bunch of named attributes (from Alex Martelli bunch)"""

    def __init__(self, **kwargs: Any) -> None:
        self.__dict__.update(kwargs)


class Args(Bunch):
    """Subclass of Bunch to write argparse args more naturally."""

    flags: Tuple[Any, ...]
    kwargs: Dict[str, Any]

    def __init__(self, *flags: Any, **kwargs: Any) -> None:
        super().__init__(flags=tuple(flags), kwargs=kwargs)
