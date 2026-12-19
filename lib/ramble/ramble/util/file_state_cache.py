# Copyright 2022-2026 The Ramble Authors
#
# Licensed under the Apache License, Version 2.0 <LICENSE-APACHE or
# https://www.apache.org/licenses/LICENSE-2.0> or the MIT license
# <LICENSE-MIT or https://opensource.org/licenses/MIT>, at your
# option. This file may not be copied, modified, or distributed
# except according to those terms.

"""Persistent JSON cache validated against on-disk file or directory state."""

import os

import ramble.util.hashing
from ramble.util import json_util
from ramble.util.file_cache import CacheError, FileCache
from ramble.util.lock import LockError


class FileStateCache:
    """Persistent JSON cache validated against on-disk file or directory state.

    Each entry maps a key to caller-supplied metadata and a lightweight
    fingerprint of a target file or directory on disk (file size and mtime, or
    a recursive directory state hash). Entries are treated as hits only when
    both the metadata and the on-disk state match.
    """

    def __init__(self, cache_dir, cache_name):
        """Create a JSON file state cache stored at ``<cache_dir>/<cache_name>``.

        Args:
            cache_dir: Directory where the cache file is stored. Created lazily
                on write.
            cache_name: Name of the cache file inside ``cache_dir``.
        """
        self.cache_dir = cache_dir
        self.cache_name = cache_name
        self._file_cache = None
        self._cache = None

    @property
    def path(self):
        """Full path to the cache file on disk."""
        return os.path.join(self.cache_dir, self.cache_name)

    def _get_file_cache(self):
        if self._file_cache is None:
            self._file_cache = FileCache(self.cache_dir)
        return self._file_cache

    def _load(self):
        """Load and return the cached dictionary from disk."""
        if self._cache is None:
            self._cache = {}
            if os.path.isfile(self.path):
                try:
                    file_cache = self._get_file_cache()
                    with file_cache.read_transaction(self.cache_name) as f:
                        data = json_util.load(f)
                    if isinstance(data, dict):
                        self._cache = data
                except (OSError, ValueError, CacheError, LockError):
                    self._cache = {}
        return self._cache

    @staticmethod
    def path_state(target_path):
        """Return lightweight filesystem state for target_path, or None if missing."""
        if not target_path or not os.path.exists(target_path):
            return None
        if os.path.isdir(target_path):
            dir_state = []
            for root, dirs, files in os.walk(target_path):
                for d in dirs:
                    rel_path = os.path.relpath(os.path.join(root, d), target_path)
                    dir_state.append((rel_path, "dir", 0, 0))
                for f in files:
                    f_path = os.path.join(root, f)
                    try:
                        st = os.lstat(f_path)
                    except OSError:
                        return None
                    rel_path = os.path.relpath(f_path, target_path)
                    dir_state.append((rel_path, "file", st.st_size, st.st_mtime_ns))
            if not dir_state:
                return None
            dir_state.sort()
            return {
                "type": "dir",
                "state_hash": ramble.util.hashing.hash_json(dir_state),
            }
        if os.path.isfile(target_path):
            try:
                st = os.stat(target_path)
            except OSError:
                return None
            return {
                "type": "file",
                "size": st.st_size,
                "mtime_ns": st.st_mtime_ns,
            }
        return None

    def check(self, key, metadata):
        """Return True if key exists, metadata matches, and target_path is unchanged."""
        entry = self._load().get(key)
        if not isinstance(entry, dict):
            return False
        if entry.get("metadata") != metadata:
            return False
        state = self.path_state(entry.get("target_path"))
        return state is not None and state == entry.get("state")

    def update(self, key, target_path, metadata):
        """Record metadata and filesystem state for target_path and persist to disk."""
        state = self.path_state(target_path)
        if state is None:
            return
        file_cache = self._get_file_cache()
        file_cache.init_entry(self.cache_name)
        with file_cache.write_transaction(self.cache_name) as (orig_file, tmp_file):
            cache = {}
            if orig_file is not None:
                try:
                    data = json_util.load(orig_file)
                    if isinstance(data, dict):
                        cache = data
                except (OSError, ValueError):
                    cache = {}
            cache[key] = {
                "metadata": metadata,
                "target_path": target_path,
                "state": state,
            }
            json_util.dump(cache, tmp_file)
        self._cache = cache
