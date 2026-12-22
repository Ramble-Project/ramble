# Copyright 2022-2026 The Ramble Authors
#
# Licensed under the Apache License, Version 2.0 <LICENSE-APACHE or
# https://www.apache.org/licenses/LICENSE-2.0> or the MIT license
# <LICENSE-MIT or https://opensource.org/licenses/MIT>, at your
# option. This file may not be copied, modified, or distributed
# except according to those terms.

import code
import os
import signal
import sys

import ramble.util.debug as debug


def test_register_interrupt_handler(monkeypatch):
    registered = {}

    def fake_signal(sig, handler):
        registered["sig"] = sig
        registered["handler"] = handler

    monkeypatch.setattr(signal, "signal", fake_signal)

    debug.register_interrupt_handler()

    assert registered["sig"] == signal.SIGINT
    assert registered["handler"] is debug.debug_handler


def test_debug_handler(monkeypatch):
    captured = {}

    class FakeConsole:
        def __init__(self, locals_dict):
            captured["locals"] = locals_dict

        def interact(self, banner=None):
            captured["banner"] = banner

    def fake_exit(code_num):
        captured["exit_code"] = code_num

    monkeypatch.setattr(code, "InteractiveConsole", FakeConsole)
    monkeypatch.setattr(os, "_exit", fake_exit)

    local_sentinel = "debug_local_value"
    frame = sys._getframe()
    debug.debug_handler(signal.SIGINT, frame)

    assert captured["locals"]["_frame"] is frame
    assert captured["locals"]["local_sentinel"] == local_sentinel
    assert "test_debug_handler" in captured["locals"]
    assert captured["banner"].startswith("Signal received : entering python shell.\nTraceback:\n")
    assert captured["exit_code"] == 1


def test_debug_handler_none_frame(monkeypatch):
    captured = {}

    class FakeConsole:
        def __init__(self, locals_dict):
            captured["locals"] = locals_dict

        def interact(self, banner=None):
            captured["banner"] = banner

    def fake_exit(code_num):
        captured["exit_code"] = code_num

    monkeypatch.setattr(code, "InteractiveConsole", FakeConsole)
    monkeypatch.setattr(os, "_exit", fake_exit)

    debug.debug_handler(signal.SIGINT, None)

    assert captured["locals"] == {"_frame": None}
    assert captured["banner"].startswith("Signal received : entering python shell.\nTraceback:\n")
    assert captured["exit_code"] == 1
