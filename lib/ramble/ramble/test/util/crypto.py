# Copyright 2022-2026 The Ramble Authors
#
# Licensed under the Apache License, Version 2.0 <LICENSE-APACHE or
# https://www.apache.org/licenses/LICENSE-2.0> or the MIT license
# <LICENSE-MIT or https://opensource.org/licenses/MIT>, at your
# option. This file may not be copied, modified, or distributed
# except according to those terms.
"""Unit tests for ramble.util.crypto."""

import hashlib
import sys

import pytest

from ramble.util import crypto


@pytest.mark.parametrize(
    "algo,digest_bytes",
    [
        ("md5", 16),
        ("sha1", 20),
        ("sha224", 28),
        ("sha256", 32),
        ("sha384", 48),
        ("sha512", 64),
    ],
)
def test_hashes_and_algo_lookup(algo, digest_bytes):
    assert crypto.hashes[algo] == digest_bytes
    digest = "a" * (digest_bytes * 2)
    assert crypto.hash_algo_for_digest(digest) == algo
    hash_fun = crypto.hash_fun_for_algo(algo)
    assert crypto.hash_fun_for_digest(digest) is hash_fun
    assert hash_fun().name.lower() == algo


@pytest.mark.parametrize("bad_digest", ["", "abc", "a" * 31, "a" * 33, "a" * 10, "a" * 130])
def test_hash_algo_for_digest_invalid(bad_digest):
    with pytest.raises(ValueError, match="no hash algorithm"):
        crypto.hash_algo_for_digest(bad_digest)


def test_hash_fun_for_algo_unknown():
    with pytest.raises(AttributeError):
        crypto.hash_fun_for_algo("not_a_real_hash_algo")


def test_md5_fips_usedforsecurity_fallback(monkeypatch):
    """Ensure md5 gracefully retries with usedforsecurity=False when FIPS blocks it."""
    monkeypatch.setattr(crypto, "_hash_functions", {})

    real_new = hashlib.new
    calls = []

    def fake_new(name, *args, **kwargs):
        calls.append((name, kwargs))
        if name == "md5" and kwargs.get("usedforsecurity", True) is not False:
            raise ValueError("[digital envelope routines] unsupported")
        return real_new(name, *args)

    monkeypatch.setattr(hashlib, "new", fake_new)

    md5_fun = crypto.hash_fun_for_algo("md5")
    h = md5_fun()
    h.update(b"ramble")
    assert h.hexdigest() == hashlib.md5(b"ramble").hexdigest()
    assert any(kw.get("usedforsecurity") is False for _, kw in calls)


@pytest.mark.parametrize("algo", ["md5", "sha1", "sha224", "sha256", "sha384", "sha512"])
@pytest.mark.parametrize("block_size", [7, 2**20])
def test_checksum_and_checker(tmp_path, algo, block_size):
    payload = b"ramble crypto test payload\n" * 50
    target = tmp_path / "payload.bin"
    target.write_bytes(payload)

    expected = getattr(hashlib, algo)(payload).hexdigest()

    assert crypto.checksum(crypto.hash_fun_for_algo(algo), str(target), block_size=block_size) == (
        expected
    )

    checker = crypto.Checker(expected, block_size=block_size)
    assert checker.hash_name == algo
    assert checker.sum is None
    assert checker.check(str(target)) is True
    assert checker.sum == expected

    wrong_digest = ("0" if expected[0] != "0" else "1") + expected[1:]
    bad_checker = crypto.Checker(wrong_digest, block_size=block_size)
    assert bad_checker.check(str(target)) is False
    assert bad_checker.sum == expected


def test_checksum_empty_file(tmp_path):
    empty = tmp_path / "empty.bin"
    empty.write_bytes(b"")
    expected = hashlib.sha256(b"").hexdigest()
    assert crypto.checksum(hashlib.sha256, str(empty)) == expected


def test_checker_invalid_digest():
    with pytest.raises(ValueError, match="no hash algorithm"):
        crypto.Checker("short")


def test_checker_case_insensitive_hexdigest(tmp_path):
    payload = b"uppercase hex digest check\n"
    target = tmp_path / "payload.bin"
    target.write_bytes(payload)

    expected_lower = hashlib.sha256(payload).hexdigest()
    checker = crypto.Checker(expected_lower.upper())
    assert checker.hexdigest == expected_lower
    assert checker.check(str(target)) is True
    assert checker.sum == expected_lower


@pytest.mark.parametrize("bits", [0, 1, 4, 7, 8, 9, 12, 16, 31, 63, 64, 160])
def test_prefix_bits(bits):
    data = hashlib.sha1(b"ramble-stage-lock-test").digest()
    bit_str = "".join(f"{b:08b}" for b in data)
    expected = 0 if bits == 0 else int(bit_str[:bits], 2)

    assert crypto.prefix_bits(data, bits) == expected
    assert crypto.prefix_bits(bytearray(data), bits) == expected


def test_prefix_bits_bounds():
    assert crypto.prefix_bits(b"", 0) == 0
    with pytest.raises(ValueError, match="non-negative"):
        crypto.prefix_bits(b"\xff", -1)
    with pytest.raises(ValueError, match="Cannot extract"):
        crypto.prefix_bits(b"\xff", 9)


@pytest.mark.parametrize(
    "num,expected",
    [
        (0, 0),
        (1, 1),
        (2, 2),
        (3, 2),
        (4, 3),
        (255, 8),
        (256, 9),
        (-5, 3),
        (sys.maxsize, sys.maxsize.bit_length()),
    ],
)
def test_bit_length(num, expected):
    assert crypto.bit_length(num) == expected
