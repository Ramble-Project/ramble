# Copyright 2022-2026 The Ramble Authors
#
# Licensed under the Apache License, Version 2.0 <LICENSE-APACHE or
# https://www.apache.org/licenses/LICENSE-2.0> or the MIT license
# <LICENSE-MIT or https://opensource.org/licenses/MIT>, at your
# option. This file may not be copied, modified, or distributed
# except according to those terms.

import argparse
import os
import shutil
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


def _is_same_or_ancestor(candidate, target):
    try:
        return os.path.commonpath([candidate, target]) == candidate
    except ValueError:
        return False


def _is_strictly_inside(candidate, parent):
    return candidate != parent and _is_same_or_ancestor(parent, candidate)


def _entry_path(path):
    """Resolve symlinks in parent directories without dereferencing the leaf."""
    norm = os.path.normpath(os.path.abspath(path))
    parent = os.path.dirname(norm)
    base = os.path.basename(norm)
    return os.path.join(os.path.realpath(parent), base)


def _ensure_dir_writable(path):
    mode = os.lstat(path).st_mode
    if (mode & stat.S_IRWXU) != stat.S_IRWXU:
        os.chmod(path, mode | stat.S_IRWXU)


def _make_dirs_writable(path):
    """Ensure directories under path are owner-readable/writable/searchable.

    Only modifies non-symlink directories so symlinks are never dereferenced
    and file permission bits (including potential hardlinks) are left intact.
    """
    if os.path.islink(path) or not os.path.isdir(path):
        return
    _ensure_dir_writable(path)
    for root, dirs, _ in os.walk(path, topdown=True, followlinks=False):
        for name in dirs:
            entry = os.path.join(root, name)
            if not os.path.islink(entry):
                _ensure_dir_writable(entry)


def _prepare_into_dir(method, srcs, dst_dir):
    """Prepare existing destination entries when staging into a directory."""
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
            real_src = os.path.realpath(src)
            real_target = os.path.realpath(target)
            if not _is_same_or_ancestor(real_target, real_src):
                _make_dirs_writable(target)


def perform_stage(args):
    method = args.method
    dst = args.dst
    srcs = args.srcs
    replace = args.replace

    if not dst:
        print("Destination path must not be empty.", file=sys.stderr)
        return 1

    if args.into_dir and args.no_into_dir:
        print("Cannot pass both --into-dir and --no-into-dir.", file=sys.stderr)
        return 1

    into_dir = (
        args.into_dir or dst in (".", "..") or dst.endswith((os.sep, f"{os.sep}.", f"{os.sep}.."))
    )
    if into_dir and replace:
        print(
            f"Refusing to use --replace when staging into directory '{dst}'.",
            file=sys.stderr,
        )
        return 1

    if not into_dir and len(srcs) > 1:
        if replace:
            print("Refusing to use --replace with multiple source paths.", file=sys.stderr)
            return 1
        into_dir = True

    if not into_dir and args.run_dir and os.path.exists(dst) and not os.path.islink(dst):
        real_run_dir = os.path.realpath(args.run_dir)
        real_dst = os.path.realpath(dst)
        if _is_same_or_ancestor(real_dst, real_run_dir):
            if replace:
                print(
                    f"Refusing to replace destination '{dst}' because it is the same as "
                    f"or contains experiment run directory '{args.run_dir}'.",
                    file=sys.stderr,
                )
                return 1
            into_dir = True

    norm_dst = os.path.normpath(dst)
    cmd_srcs = srcs

    if into_dir:
        os.makedirs(norm_dst, exist_ok=True)
        _prepare_into_dir(method, srcs, norm_dst)
    else:
        src = srcs[0]
        parent = os.path.dirname(norm_dst)
        if parent:
            os.makedirs(parent, exist_ok=True)

        if method in COPY_METHODS:
            if os.path.islink(dst):
                if os.path.exists(src) and _entry_path(dst) != _entry_path(src):
                    os.unlink(dst)
            elif os.path.isdir(src):
                if os.path.isdir(dst):
                    real_src = os.path.realpath(src)
                    real_dst = os.path.realpath(dst)
                    if replace:
                        if not args.run_dir:
                            print(
                                "Refusing to use --replace without --run-dir.",
                                file=sys.stderr,
                            )
                            return 1
                        if not os.path.exists(args.run_dir):
                            print(
                                f"Refusing to use --replace because --run-dir "
                                f"'{args.run_dir}' does not exist.",
                                file=sys.stderr,
                            )
                            return 1
                        real_run_dir = os.path.realpath(args.run_dir)
                        if not _is_strictly_inside(real_dst, real_run_dir):
                            print(
                                f"Refusing to remove '{dst}' because it is outside "
                                f"experiment run directory '{args.run_dir}'.",
                                file=sys.stderr,
                            )
                            return 1
                        if _is_same_or_ancestor(real_dst, real_src):
                            print(
                                f"Refusing to remove destination '{dst}' because it is "
                                f"the same as or contains source '{src}'.",
                                file=sys.stderr,
                            )
                            return 1
                        _make_dirs_writable(dst)
                        shutil.rmtree(dst)
                    else:
                        if real_dst == real_src:
                            print(
                                f"Source '{src}' and destination '{dst}' are the same directory.",
                                file=sys.stderr,
                            )
                            return 1
                        if args.run_dir and not args.no_into_dir:
                            real_run_dir = os.path.realpath(args.run_dir)
                            if not _is_strictly_inside(real_dst, real_run_dir):
                                print(
                                    f"Destination '{dst}' already exists outside experiment "
                                    f"run directory '{args.run_dir}'; pass into_dir=True (or a "
                                    "trailing '/') to stage into it, or into_dir=False to "
                                    "overlay its contents.",
                                    file=sys.stderr,
                                )
                                return 1
                        if not _is_same_or_ancestor(real_dst, real_src):
                            _ensure_dir_writable(dst)
                            entries = [os.path.join(src, name) for name in os.listdir(src)]
                            _prepare_into_dir(method, entries, norm_dst)
                        # Copy contents via '<src>/.' so POSIX cp overlays without nesting
                        cmd_srcs = [os.path.join(src.rstrip(os.sep) or os.sep, ".")]
                elif os.path.lexists(dst):
                    os.unlink(dst)
            elif os.path.isdir(dst):
                _prepare_into_dir(method, srcs, norm_dst)

            # Unlike cp, rsync without a trailing slash creates dst/<basename(src)> even on
            # Run 1 (and after --replace / symlink unlink), so always copy directory contents.
            if method == "rsync" and os.path.isdir(src):
                cmd_srcs = [src.rstrip(os.sep) + os.sep]
        elif method == "symbolic_link":
            if os.path.islink(dst):
                if _entry_path(dst) != _entry_path(src):
                    os.unlink(dst)
            elif os.path.isdir(dst):
                _prepare_into_dir(method, srcs, norm_dst)

    cmd = METHOD_COMMANDS[method] + ["--"] + cmd_srcs + [dst]
    result = subprocess.run(cmd, check=False)
    return result.returncode


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Ramble File Stager")
    parser.add_argument(
        "--method",
        required=True,
        choices=sorted(METHOD_COMMANDS.keys()),
        help="Staging method to execute",
    )
    parser.add_argument("--dst", required=True, help="Destination path")
    parser.add_argument(
        "--run-dir",
        default=None,
        help="Experiment run directory (required for --replace; bounds removal/implicit overlay)",
    )
    parser.add_argument(
        "--into-dir",
        action="store_true",
        help="Treat destination as an enclosing directory to stage entries into",
    )
    parser.add_argument(
        "--no-into-dir",
        action="store_true",
        help="Explicitly treat destination as the target path rather than an enclosing directory",
    )
    parser.add_argument(
        "--replace",
        action="store_true",
        help="When copying a directory onto an existing directory, remove dst first",
    )
    parser.add_argument("srcs", nargs="+", help="Source path(s) to stage")

    sys.exit(perform_stage(parser.parse_args()))
