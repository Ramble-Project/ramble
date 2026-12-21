# Copyright 2022-2026 The Ramble Authors
#
# Licensed under the Apache License, Version 2.0 <LICENSE-APACHE or
# https://www.apache.org/licenses/LICENSE-2.0> or the MIT license
# <LICENSE-MIT or https://opensource.org/licenses/MIT>, at your
# option. This file may not be copied, modified, or distributed
# except according to those terms.

import argparse
import os
import stat
import subprocess
import sys

METHOD_COMMANDS = {
    "cp": ["cp", "-fLr"],
    "rsync": ["rsync", "-Lr"],
    "symbolic_link": ["ln", "-sfn"],
    "hard_link": ["ln", "-f"],
    "install": ["install", "-m", "755"],
}
COPY_METHODS = ("cp", "rsync")


class _StageError(Exception):
    pass


def _is_same_or_ancestor(candidate, target):
    try:
        return os.path.commonpath([candidate, target]) == candidate
    except ValueError:
        return False


def _entry_path(path):
    """Resolve symlinks in parent directories without dereferencing the leaf."""
    norm = os.path.normpath(os.path.abspath(path))
    return os.path.join(os.path.realpath(os.path.dirname(norm)), os.path.basename(norm))


def _ensure_dir_writable(path):
    mode = os.lstat(path).st_mode
    if (mode & stat.S_IRWXU) != stat.S_IRWXU:
        os.chmod(path, mode | stat.S_IRWXU)


def _make_dirs_writable(path):
    """Ensure non-symlink directories under path have owner rwx (leaving files intact)."""
    if os.path.islink(path) or not os.path.isdir(path):
        return
    _ensure_dir_writable(path)
    for root, dirs, _ in os.walk(path, topdown=True, followlinks=False):
        for name in dirs:
            entry = os.path.join(root, name)
            if not os.path.islink(entry):
                _ensure_dir_writable(entry)


def _prepare_into_dir(method, srcs, dst_dir):
    """Unlink conflicting symlinks and ensure matching subdirs are writable."""
    if method not in (*COPY_METHODS, "symbolic_link"):
        return
    for src in srcs:
        base = os.path.basename(src.rstrip(os.sep))
        if not base or base in (".", ".."):
            continue
        target = os.path.join(dst_dir, base)
        if os.path.islink(target):
            if _entry_path(target) != _entry_path(src) and (
                method == "symbolic_link" or os.path.exists(src)
            ):
                os.unlink(target)
        elif method in COPY_METHODS and os.path.isdir(target) and os.path.isdir(src):
            if not _is_same_or_ancestor(os.path.realpath(target), os.path.realpath(src)):
                _make_dirs_writable(target)


def _unlink_if_safe_link(src, dst, run_dir, require_src_exists):
    if not os.path.islink(dst):
        return False
    if (
        run_dir
        and os.path.isdir(dst)
        and not _is_same_or_ancestor(os.path.realpath(run_dir), _entry_path(dst))
    ):
        raise _StageError(
            f"Destination '{dst}' is a directory symlink outside '{run_dir}'; "
            "append '/' (or '/.') to stage into it."
        )
    if _entry_path(dst) != _entry_path(src) and (not require_src_exists or os.path.exists(src)):
        os.unlink(dst)
    return True


def _prepare_copy_explicit(method, src, dst, norm_dst, run_dir):
    cmd_srcs = [src]
    if _unlink_if_safe_link(src, dst, run_dir, require_src_exists=True):
        pass
    elif os.path.isdir(src):
        if os.path.isdir(dst):
            real_src, real_dst = os.path.realpath(src), os.path.realpath(dst)
            if real_dst == real_src:
                raise _StageError(
                    f"Source '{src}' and destination '{dst}' are the same directory."
                )
            if run_dir and not _is_same_or_ancestor(os.path.realpath(run_dir), real_dst):
                raise _StageError(
                    f"Destination '{dst}' already exists outside '{run_dir}'; "
                    "append '/' (or '/.') to stage into it."
                )
            if not _is_same_or_ancestor(real_dst, real_src):
                _ensure_dir_writable(dst)
                entries = [os.path.join(src, name) for name in os.listdir(src)]
                _prepare_into_dir(method, entries, norm_dst)
            # Copy contents via '<src>/.' so POSIX cp overlays without nesting
            cmd_srcs = [os.path.join(src.rstrip(os.sep) or os.sep, ".")]
        elif os.path.lexists(dst):
            os.unlink(dst)
    elif os.path.isdir(dst):
        _prepare_into_dir(method, [src], norm_dst)

    # Unlike cp, rsync without a trailing slash creates dst/<basename(src)> even on Run 1.
    if method == "rsync" and os.path.isdir(src):
        return [src.rstrip(os.sep) + os.sep]
    return cmd_srcs


def perform_stage(args):
    try:
        method, dst, srcs, run_dir = args.method, args.dst, args.srcs, args.run_dir
        if not dst:
            raise _StageError("Destination path must not be empty.")

        into_dir = (
            len(srcs) > 1
            or dst in (".", "..")
            or dst.endswith((os.sep, f"{os.sep}.", f"{os.sep}.."))
            or (
                bool(run_dir)
                and os.path.exists(dst)
                and not os.path.islink(dst)
                and _is_same_or_ancestor(os.path.realpath(dst), os.path.realpath(run_dir))
            )
        )
        norm_dst = os.path.normpath(dst)
        cmd_srcs = srcs

        if into_dir:
            os.makedirs(norm_dst, exist_ok=True)
            _prepare_into_dir(method, srcs, norm_dst)
        else:
            parent = os.path.dirname(norm_dst)
            if parent:
                os.makedirs(parent, exist_ok=True)
            if method in COPY_METHODS:
                cmd_srcs = _prepare_copy_explicit(method, srcs[0], dst, norm_dst, run_dir)
            elif method == "symbolic_link":
                if not _unlink_if_safe_link(srcs[0], dst, run_dir, require_src_exists=False):
                    if os.path.isdir(dst):
                        _prepare_into_dir(method, srcs, norm_dst)
    except _StageError as err:
        print(err, file=sys.stderr)
        return 1

    return subprocess.run(
        METHOD_COMMANDS[method] + ["--"] + cmd_srcs + [dst], check=False
    ).returncode


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Ramble File Stager")
    parser.add_argument("--method", required=True, choices=sorted(METHOD_COMMANDS.keys()))
    parser.add_argument("--dst", required=True, help="Destination path")
    parser.add_argument("--run-dir", default=None, help="Experiment run directory")
    parser.add_argument("srcs", nargs="+", help="Source path(s) to stage")
    sys.exit(perform_stage(parser.parse_args()))
