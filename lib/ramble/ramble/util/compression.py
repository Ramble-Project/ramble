# Copyright 2022-2026 The Ramble Authors
#
# Licensed under the Apache License, Version 2.0 <LICENSE-APACHE or
# https://www.apache.org/licenses/LICENSE-2.0> or the MIT license
# <LICENSE-MIT or https://opensource.org/licenses/MIT>, at your
# option. This file may not be copied, modified, or distributed
# except according to those terms.

"""Standard-library archive detection and decompression utilities."""

import bz2
import gzip
import lzma
import os
import re
import shutil
import subprocess
import tarfile
import zipfile
import zlib
from itertools import product
from typing import Any, Callable, Iterable, List, Optional, Tuple, Type

# Supported archive extensions.
PRE_EXTS: List[str] = ["tar", "TAR"]
EXTS: List[str] = ["gz", "bz2", "xz", "Z"]
NOTAR_EXTS: List[str] = ["zip", "tgz", "tbz", "tbz2", "txz"]

# Add PRE_EXTS and EXTS last so that .tar.gz is matched *before* .tar or .gz.
ALLOWED_ARCHIVE_TYPES: List[str] = (
    [".".join(ext) for ext in product(PRE_EXTS, EXTS)] + PRE_EXTS + EXTS + NOTAR_EXTS
)

#: Exception types that indicate a file could not be decompressed (e.g., not a valid archive).
DECOMPRESSION_ERRORS: Tuple[Type[BaseException], ...] = (
    tarfile.TarError,
    zipfile.BadZipFile,
    lzma.LZMAError,
    zlib.error,
    OSError,
    EOFError,
    subprocess.CalledProcessError,
)

_SOURCEFORGE_DOWNLOAD_RE = re.compile(r"((?:sourceforge\.net|sf\.net)/.*)/download$")


def _strip_suffix(name: str, suffix: str) -> str:
    """Remove a literal trailing suffix from ``name`` (Python 3.6-safe)."""
    if suffix and name.endswith(suffix):
        return name[: -len(suffix)]
    return name


def _normalize_extension(ext: Optional[str]) -> Optional[str]:
    """Strip any leading dot from an explicit extension string."""
    if ext is None:
        return None
    normalized = ext.lstrip(".")
    return normalized or None


def _detect_extension(path: str) -> Optional[str]:
    """Return the matched archive extension for ``path``, or ``None``."""
    # Strip SourceForge /download suffix.
    if _SOURCEFORGE_DOWNLOAD_RE.search(path):
        path = os.path.dirname(path)

    for ext in ALLOWED_ARCHIVE_TYPES:
        if path.endswith(f".{ext}"):
            return ext
    return None


def allowed_archive(path: str) -> bool:
    """Return True if ``path`` ends with a supported archive extension."""
    return bool(path) and any(path.endswith(f".{ext}") for ext in ALLOWED_ARCHIVE_TYPES)


def strip_extension(path: str) -> str:
    """Get the part of ``path`` that does not include its compressed type extension."""
    for ext in ALLOWED_ARCHIVE_TYPES:
        suffix = f".{ext}"
        if path.endswith(suffix):
            return path[: -len(suffix)]
    return path


def extension(path: Optional[str]) -> Optional[str]:
    """Get the archive extension for ``path``."""
    if path is None:
        raise ValueError("Can't call extension() on None")
    return _detect_extension(path)


def _validate_extract_path(real_dest: str, member_path: str) -> str:
    """Validate that an archive member extracts safely inside ``real_dest``.

    Raises:
        ValueError: If ``member_path`` is absolute or traverses outside ``real_dest``.
    """
    if os.path.isabs(member_path) or member_path.startswith(("/", "\\")):
        raise ValueError(f"Unsafe absolute path in archive: {member_path!r}")

    normalized = member_path.replace("\\", "/")
    target = os.path.realpath(os.path.join(real_dest, normalized))
    try:
        common = os.path.commonpath([real_dest, target])
    except ValueError as exc:
        raise ValueError(f"Unsafe path traversal in archive: {member_path!r}") from exc

    if common != real_dest:
        raise ValueError(f"Unsafe path traversal in archive: {member_path!r}")

    return target


def _validate_tar_members(members: Iterable[tarfile.TarInfo], real_dest: str) -> None:
    """Validate all tar members against path traversal and escaping links."""
    for member in members:
        target = _validate_extract_path(real_dest, member.name)
        if member.issym() or member.islnk():
            linkname = member.linkname
            if os.path.isabs(linkname) or linkname.startswith(("/", "\\")):
                raise ValueError(
                    f"Unsafe absolute link target in archive: {member.name!r} -> {linkname!r}"
                )
            normalized_link = linkname.replace("\\", "/")
            base_dir = os.path.dirname(target) if member.issym() else real_dest
            link_target = os.path.realpath(os.path.join(base_dir, normalized_link))
            try:
                common = os.path.commonpath([real_dest, link_target])
            except ValueError as exc:
                raise ValueError(
                    f"Unsafe link target in archive: {member.name!r} -> {linkname!r}"
                ) from exc
            if common != real_dest:
                raise ValueError(f"Unsafe link target in archive: {member.name!r} -> {linkname!r}")


def _decompress_stream(
    archive_file: str,
    opener: Callable[[str, str], Any],
    suffix: str,
) -> None:
    """Stream-decompress a single compressed file into the current working directory."""
    basename = os.path.basename(archive_file)
    decompressed_name = _strip_suffix(basename, suffix) or basename
    destination = os.path.join(os.getcwd(), decompressed_name)
    if os.path.exists(destination) and os.path.samefile(archive_file, destination):
        raise ValueError(
            f"Cannot decompress {archive_file!r} in-place onto itself in {os.getcwd()!r}"
        )

    try:
        with opener(archive_file, "rb") as f_in, open(destination, "wb") as f_out:
            shutil.copyfileobj(f_in, f_out)
    except BaseException:
        if os.path.exists(destination):
            os.remove(destination)
        raise


def _gunzip(archive_file: str) -> None:
    """Decompress a ``.gz`` file into the current working directory."""
    _decompress_stream(archive_file, gzip.open, ".gz")


def _bunzip2(archive_file: str) -> None:
    """Decompress a ``.bz2`` file into the current working directory."""
    _decompress_stream(archive_file, bz2.open, ".bz2")


def _unxz(archive_file: str) -> None:
    """Decompress a ``.xz`` file into the current working directory."""
    _decompress_stream(archive_file, lzma.open, ".xz")


def _unzip(archive_file: str) -> None:
    """Extract a ``.zip`` archive into the current working directory.

    Validates all member paths against path traversal and preserves Unix file
    permissions (including executable bits) recorded in the zip metadata.
    """
    dest_dir = os.getcwd()
    real_dest = os.path.realpath(dest_dir)
    with zipfile.ZipFile(archive_file, "r") as zf:
        infos = zf.infolist()
        for info in infos:
            _validate_extract_path(real_dest, info.filename)
        for info in infos:
            extracted_path = zf.extract(info, path=dest_dir)
            if not info.is_dir():
                unix_mode = info.external_attr >> 16
                perm = unix_mode & 0o777
                if perm:
                    os.chmod(extracted_path, perm)


def _untar(archive_file: str) -> None:
    """Extract a tar archive (plain, gz, bz2, or xz) into the current working directory."""
    dest_dir = os.getcwd()
    real_dest = os.path.realpath(dest_dir)
    with tarfile.open(archive_file, "r:*") as tf:
        _validate_tar_members(tf.getmembers(), real_dest)
        if hasattr(tarfile, "data_filter"):
            try:
                tf.extractall(path=dest_dir, filter="data")
            except tarfile.FilterError as exc:
                raise ValueError(str(exc)) from exc
        else:
            tf.extractall(path=dest_dir)


def _uncompress_z(archive_file: str) -> None:
    """Decompress a legacy LZW ``.Z`` file into the current working directory.

    Python's standard library does not implement LZW (``.Z``) decompression,
    so this falls back to ``uncompress`` or ``gzip``.
    """
    uncompress = shutil.which("uncompress")
    if uncompress:
        cmd = [uncompress, "-c", archive_file]
    else:
        gzip_exe = shutil.which("gzip")
        if gzip_exe:
            cmd = [gzip_exe, "-dc", archive_file]
        else:
            raise FileNotFoundError(
                "Cannot decompress .Z archive: neither 'uncompress' nor 'gzip' was found."
            )

    basename = os.path.basename(archive_file)
    decompressed_name = _strip_suffix(basename, ".Z") or basename
    destination = os.path.join(os.getcwd(), decompressed_name)
    if os.path.exists(destination) and os.path.samefile(archive_file, destination):
        raise ValueError(
            f"Cannot decompress {archive_file!r} in-place onto itself in {os.getcwd()!r}"
        )

    try:
        with open(destination, "wb") as f_out:
            subprocess.run(cmd, stdout=f_out, check=True)
    except BaseException:
        if os.path.exists(destination):
            os.remove(destination)
        raise


def _untar_z(archive_file: str) -> None:
    """Extract a legacy ``.tar.Z`` archive into the current working directory.

    Python's standard library does not implement LZW (``.Z``) decompression,
    so this falls back to the system ``tar`` executable.
    """
    tar_exe = shutil.which("tar")
    if not tar_exe:
        raise FileNotFoundError("Cannot extract .tar.Z archive: 'tar' executable was not found.")
    subprocess.run([tar_exe, "-oxf", archive_file], check=True)


def decompressor_for(path: str, extension: Optional[str] = None) -> Callable[[str], None]:
    """Get the appropriate decompressor callable for ``path``."""
    ext = _normalize_extension(extension)
    if ext is None:
        ext = _detect_extension(path)

    if ext == "zip":
        return _unzip
    if ext == "gz":
        return _gunzip
    if ext == "bz2":
        return _bunzip2
    if ext == "xz":
        return _unxz
    if ext == "Z":
        return _uncompress_z
    if ext in ("tar.Z", "TAR.Z"):
        return _untar_z

    return _untar
