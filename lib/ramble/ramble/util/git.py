# Copyright 2022-2026 The Ramble Authors
#
# Licensed under the Apache License, Version 2.0 <LICENSE-APACHE or
# https://www.apache.org/licenses/LICENSE-2.0> or the MIT license
# <LICENSE-MIT or https://opensource.org/licenses/MIT>, at your
# option. This file may not be copied, modified, or distributed
# except according to those terms.

"""Single util module where Ramble should get a git executable."""

import functools
import sys
from typing import Optional

import ramble.util.executable as exe


@functools.lru_cache(maxsize=None)
def git(required: bool = False) -> Optional[exe.PrefixedExecutable]:
    """Get a git executable.

    Arguments:
        required: if ``True``, fail if ``git`` is not found. By default return ``None``.
    """
    git_exe: Optional[exe.PrefixedExecutable] = exe.which("git", required=required)

    # If we're running under pytest, add this to ignore the fix for CVE-2022-39253 in
    # git 2.38.1+. Do this in one place; we need git to do this in all parts of Ramble.
    if git_exe and "pytest" in sys.modules:
        git_exe.add_default_arg("-c")
        git_exe.add_default_arg("protocol.file.allow=always")

    return git_exe
