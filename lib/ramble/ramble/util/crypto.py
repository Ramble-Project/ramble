# Copyright 2022-2026 The Ramble Authors
#
# Licensed under the Apache License, Version 2.0 <LICENSE-APACHE or
# https://www.apache.org/licenses/LICENSE-2.0> or the MIT license
# <LICENSE-MIT or https://opensource.org/licenses/MIT>, at your
# option. This file may not be copied, modified, or distributed
# except according to those terms.

"""Standard-library cryptographic hashing and checksum utilities."""

import hashlib
from typing import Any, Callable, Dict, Optional, Union

#: Set of hash algorithms that Ramble can use, mapped to digest size in bytes.
hashes: Dict[str, int] = {
    "md5": 16,
    "sha1": 20,
    "sha224": 28,
    "sha256": 32,
    "sha384": 48,
    "sha512": 64,
}

#: Size of hash digests in bytes, mapped to algorithm names.
_size_to_hash: Dict[int, str] = {v: k for k, v in hashes.items()}

#: Cache of hash constructors by algorithm name.
_hash_functions: Dict[str, Callable[[], Any]] = {}


def _make_non_security_hash(algo: str) -> Callable[[], Any]:
    """Return a hash constructor with ``usedforsecurity=False`` for FIPS systems."""

    def _hasher() -> Any:
        return hashlib.new(algo, usedforsecurity=False)

    return _hasher


def hash_fun_for_algo(algo: str) -> Callable[[], Any]:
    """Get a function that can perform the specified hash algorithm."""
    hash_gen = _hash_functions.get(algo)
    if hash_gen is None:
        if algo == "md5":
            try:
                hashlib.new(algo)
                hash_gen = getattr(hashlib, algo)
            except ValueError:
                # On FIPS-enabled systems (Python 3.9+), md5 requires
                # usedforsecurity=False.
                hash_gen = _make_non_security_hash(algo)
                hash_gen()
        else:
            hash_gen = getattr(hashlib, algo)
        _hash_functions[algo] = hash_gen

    return hash_gen


def hash_algo_for_digest(hexdigest: str) -> str:
    """Get the name of the hash algorithm for a hex digest."""
    digest_bytes, remainder = divmod(len(hexdigest), 2)
    if remainder != 0 or digest_bytes not in _size_to_hash:
        raise ValueError(f"Ramble knows no hash algorithm for this digest: {hexdigest}")
    return _size_to_hash[digest_bytes]


def hash_fun_for_digest(hexdigest: str) -> Callable[[], Any]:
    """Get a hash function corresponding to a hex digest."""
    return hash_fun_for_algo(hash_algo_for_digest(hexdigest))


def checksum(hashlib_algo: Callable[[], Any], filename: str, block_size: int = 2**20) -> str:
    """Return a hex digest of ``filename`` generated using ``hashlib_algo``."""
    hasher = hashlib_algo()
    with open(filename, "rb") as file:
        while True:
            data = file.read(block_size)
            if not data:
                break
            hasher.update(data)
    return str(hasher.hexdigest())


class Checker:
    """Checks files against one particular hex digest.

    Automatically determines which hashing algorithm to use based on the length
    of the digest it is initialized with (e.g., 32 hex chars -> md5, 64 -> sha256).

    Example::

        checker = Checker(hexdigest)
        success = checker.check("downloaded.tar.gz")

    After calling :meth:`check`, the computed checksum is available in
    ``checker.sum``.
    """

    def __init__(self, hexdigest: str, block_size: int = 2**20) -> None:
        self.block_size: int = block_size
        self.hexdigest: str = hexdigest.lower()
        self.sum: Optional[str] = None
        self.hash_fun: Callable[[], Any] = hash_fun_for_digest(hexdigest)

    @property
    def hash_name(self) -> str:
        """Get the name of the hash function this Checker is using."""
        return str(self.hash_fun().name).lower()

    def check(self, filename: str) -> bool:
        """Read ``filename`` and check its checksum against ``self.hexdigest``.

        Returns ``True`` if they match, ``False`` otherwise. The actual checksum
        is stored in ``self.sum``.
        """
        self.sum = checksum(self.hash_fun, filename, block_size=self.block_size)
        return self.sum == self.hexdigest


def prefix_bits(byte_array: Union[bytes, bytearray], bits: int) -> int:
    """Return the first ``bits`` bits of a byte array as an integer."""
    if bits < 0:
        raise ValueError(f"bits must be non-negative, got {bits}")
    if bits == 0:
        return 0
    if bits > len(byte_array) * 8:
        raise ValueError(f"Cannot extract {bits} bits from byte array of length {len(byte_array)}")
    num_bytes = (bits + 7) // 8
    shift = num_bytes * 8 - bits
    return int.from_bytes(byte_array[:num_bytes], "big") >> shift


def bit_length(num: int) -> int:
    """Number of bits required to represent an integer in binary."""
    return num.bit_length()
