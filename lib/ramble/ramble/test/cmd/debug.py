# Copyright 2022-2026 The Ramble Authors
#
# Licensed under the Apache License, Version 2.0 <LICENSE-APACHE or
# https://www.apache.org/licenses/LICENSE-2.0> or the MIT license
# <LICENSE-MIT or https://opensource.org/licenses/MIT>, at your
# option. This file may not be copied, modified, or distributed
# except according to those terms.

import ramble.util.platform
from ramble.main import RambleCommand

debug = RambleCommand("debug")


def test_debug_report():
    output = debug("report")

    assert "* **Ramble:**" in output
    assert "* **Python:**" in output
    assert f"* **Platform:** {ramble.util.platform.host_architecture()}" in output
