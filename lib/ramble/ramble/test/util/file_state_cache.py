# Copyright 2022-2026 The Ramble Authors
#
# Licensed under the Apache License, Version 2.0 <LICENSE-APACHE or
# https://www.apache.org/licenses/LICENSE-2.0> or the MIT license
# <LICENSE-MIT or https://opensource.org/licenses/MIT>, at your
# option. This file may not be copied, modified, or distributed
# except according to those terms.

import os

from ramble.util.file_state_cache import FileStateCache


def test_file_state_cache_dir(tmpdir):
    """Verify directory-based cache hits and invalidation."""
    cache_dir = str(tmpdir.join("cache"))
    staged_dir = tmpdir.mkdir("staged_dir")
    file_a = staged_dir.join("a.txt")
    file_a.write("hello")
    nested_file = staged_dir.mkdir("sub").join("nested.txt")
    nested_file.write("v1")

    meta = {"url": "file:///a.tar.gz", "digest": "abc", "expand": True, "extension": "tar.gz"}
    cache = FileStateCache(cache_dir, "state_cache.json")
    cache.update("/in/dir", str(staged_dir), meta)
    assert os.path.isfile(cache.path)

    # Reload from disk: matching metadata and directory state hit the cache
    reloaded = FileStateCache(cache_dir, "state_cache.json")
    assert reloaded.check("/in/dir", meta)

    # Unknown key or changed metadata miss the cache
    assert not reloaded.check("/other", meta)
    assert not reloaded.check("/in/dir", {**meta, "digest": "xyz"})

    # Modifying an existing top-level file misses the cache
    file_a.write("hello modified")
    assert not reloaded.check("/in/dir", meta)

    # Re-caching and then modifying a nested file misses the cache
    reloaded.update("/in/dir", str(staged_dir), meta)
    assert reloaded.check("/in/dir", meta)
    nested_file.write("v2-longer")
    assert not reloaded.check("/in/dir", meta)

    # Re-caching and then adding a new file misses the cache
    reloaded.update("/in/dir", str(staged_dir), meta)
    staged_dir.join("b.txt").write("world")
    assert not reloaded.check("/in/dir", meta)


def test_file_state_cache_file(tmpdir):
    """Verify file-based cache hits and invalidation."""
    cache_dir = str(tmpdir.join("cache"))
    staged_file = tmpdir.join("single.cfg")
    staged_file.write("cfg=1")

    meta = {"url": "file:///single.cfg", "digest": "def", "expand": False, "extension": None}
    cache = FileStateCache(cache_dir, "state_cache.json")
    cache.update("/in/file", str(staged_file), meta)

    reloaded = FileStateCache(cache_dir, "state_cache.json")
    assert reloaded.check("/in/file", meta)

    staged_file.write("cfg=12")
    assert not reloaded.check("/in/file", meta)


def test_file_state_cache_edge_cases(tmpdir):
    """Verify missing path, empty directory, and corrupted JSON handling."""
    cache_dir = str(tmpdir.join("cache"))
    empty_dir = str(tmpdir.mkdir("empty_dir"))
    meta = {"url": "file:///a.tar.gz", "digest": None, "expand": True, "extension": "tar.gz"}

    # Missing path or empty directory should not create cache directory or file
    cache = FileStateCache(cache_dir, "state_cache.json")
    cache.update("/in/dir", None, meta)
    cache.update("/in/dir", empty_dir, meta)
    assert not os.path.exists(cache_dir)
    assert not os.path.exists(cache.path)

    # Corrupted JSON falls back cleanly to a cache miss
    os.makedirs(cache_dir, exist_ok=True)
    with open(cache.path, "w", encoding="utf-8") as f:
        f.write("{invalid-json")
    assert not cache.check("/in/dir", meta)


def test_file_state_cache_merges_updates(tmpdir):
    """Verify updates from separate FileStateCache instances do not clobber each other."""
    cache_dir = str(tmpdir.join("cache"))
    file_a = tmpdir.join("a.cfg")
    file_a.write("a=1")
    file_b = tmpdir.join("b.cfg")
    file_b.write("b=2")

    meta_a = {"url": "file:///a.cfg", "digest": "d1"}
    meta_b = {"url": "file:///b.cfg", "digest": "d2"}

    cache_a = FileStateCache(cache_dir, "state_cache.json")
    cache_b = FileStateCache(cache_dir, "state_cache.json")
    # Prime cache_b's in-memory cache before cache_a writes to disk
    assert not cache_b.check("/in/b", meta_b)

    cache_a.update("/in/a", str(file_a), meta_a)
    cache_b.update("/in/b", str(file_b), meta_b)

    reloaded = FileStateCache(cache_dir, "state_cache.json")
    assert reloaded.check("/in/a", meta_a)
    assert reloaded.check("/in/b", meta_b)
