# Copyright 2022-2026 The Ramble Authors
#
# Licensed under the Apache License, Version 2.0 <LICENSE-APACHE or
# https://www.apache.org/licenses/LICENSE-2.0> or the MIT license
# <LICENSE-MIT or https://opensource.org/licenses/MIT>, at your
# option. This file may not be copied, modified, or distributed
# except according to those terms.
"""Unit tests for ramble.util.compression."""

import bz2
import contextlib
import gzip
import io
import lzma
import os
import stat
import subprocess
import sys
import tarfile
import zipfile

import pytest

from ramble.util import compression


@contextlib.contextmanager
def _chdir(path):
    """Temporarily change the working directory and restore it on exit."""
    prev = os.getcwd()
    os.chdir(str(path))
    try:
        yield
    finally:
        os.chdir(prev)


@pytest.mark.parametrize(
    "path,expected",
    [
        ("foo.tar", True),
        ("foo.TAR", True),
        ("foo.tar.gz", True),
        ("foo.tgz", True),
        ("foo.tar.bz2", True),
        ("foo.tbz", True),
        ("foo.tbz2", True),
        ("foo.tar.xz", True),
        ("foo.txz", True),
        ("foo.tar.Z", True),
        ("foo.TAR.gz", True),
        ("foo.TAR.bz2", True),
        ("foo.TAR.xz", True),
        ("foo.TAR.Z", True),
        ("foo.zip", True),
        ("foo.gz", True),
        ("foo.bz2", True),
        ("foo.xz", True),
        ("foo.Z", True),
        ("foo.txt", False),
        ("foo.log", False),
        ("my_guitar", False),
        ("foo.tarXgz", False),
        ("", False),
    ],
)
def test_allowed_archive(path, expected):
    assert compression.allowed_archive(path) is expected


@pytest.mark.parametrize(
    "path,expected",
    [
        ("foo.tar", "tar"),
        ("foo.TAR", "TAR"),
        ("foo.tar.gz", "tar.gz"),
        ("foo.tgz", "tgz"),
        ("foo.tar.bz2", "tar.bz2"),
        ("foo.tbz", "tbz"),
        ("foo.tbz2", "tbz2"),
        ("foo.tar.xz", "tar.xz"),
        ("foo.txz", "txz"),
        ("foo.tar.Z", "tar.Z"),
        ("foo.TAR.gz", "TAR.gz"),
        ("foo.TAR.bz2", "TAR.bz2"),
        ("foo.TAR.xz", "TAR.xz"),
        ("foo.TAR.Z", "TAR.Z"),
        ("foo.zip", "zip"),
        ("foo.gz", "gz"),
        ("foo.bz2", "bz2"),
        ("foo.xz", "xz"),
        ("foo.Z", "Z"),
        ("https://sourceforge.net/projects/foo/files/foo-1.0.tar.gz/download", "tar.gz"),
        ("https://sf.net/projects/foo/files/foo-1.0.tgz/download", "tgz"),
        ("foo.txt", None),
        ("foo.tarXgz", None),
    ],
)
def test_extension(path, expected):
    assert compression.extension(path) == expected


def test_extension_none_raises():
    with pytest.raises(ValueError, match="None"):
        compression.extension(None)


@pytest.mark.parametrize(
    "path,expected",
    [
        ("foo.tar.gz", "foo"),
        ("/a/b/foo.TAR.bz2", "/a/b/foo"),
        ("foo.tgz", "foo"),
        ("foo.zip", "foo"),
        ("gzip_data.gz", "gzip_data"),
        ("config.gz", "config"),
        ("buzz.gz", "buzz"),
        ("data.bz2", "data"),
        ("data.xz", "data"),
        ("data.Z", "data"),
        ("foo.txt", "foo.txt"),
        ("foo.tarXgz", "foo.tarXgz"),
    ],
)
def test_strip_extension(path, expected):
    assert compression.strip_extension(path) == expected


@pytest.mark.parametrize(
    "ext,tar_mode",
    [
        ("tar", "w"),
        ("TAR", "w"),
        ("tar.gz", "w:gz"),
        ("tgz", "w:gz"),
        ("TAR.gz", "w:gz"),
        ("tar.bz2", "w:bz2"),
        ("tbz", "w:bz2"),
        ("tbz2", "w:bz2"),
        ("TAR.bz2", "w:bz2"),
        ("tar.xz", "w:xz"),
        ("txz", "w:xz"),
        ("TAR.xz", "w:xz"),
    ],
)
def test_decompress_tar_formats(tmp_path, ext, tar_mode):
    archive_path = tmp_path / f"sample.{ext}"
    with tarfile.open(str(archive_path), tar_mode) as tf:
        data = b"hello tar world\n"
        info = tarfile.TarInfo("pkg/hello.txt")
        info.size = len(data)
        info.mode = 0o644
        tf.addfile(info, io.BytesIO(data))

        script = b"#!/bin/sh\necho hi\n"
        exec_info = tarfile.TarInfo("pkg/bin/run.sh")
        exec_info.size = len(script)
        exec_info.mode = 0o755
        tf.addfile(exec_info, io.BytesIO(script))

        link_info = tarfile.TarInfo("pkg/link.txt")
        link_info.type = tarfile.SYMTYPE
        link_info.linkname = "hello.txt"
        tf.addfile(link_info)

    extract_dir = tmp_path / "extract"
    extract_dir.mkdir()
    with _chdir(extract_dir):
        decompress = compression.decompressor_for(str(archive_path))
        decompress(str(archive_path))

    assert (extract_dir / "pkg" / "hello.txt").read_bytes() == b"hello tar world\n"
    run_sh = extract_dir / "pkg" / "bin" / "run.sh"
    assert run_sh.read_bytes() == b"#!/bin/sh\necho hi\n"
    if sys.platform != "win32":
        assert stat.S_IMODE(run_sh.stat().st_mode) & stat.S_IXUSR
        assert (extract_dir / "pkg" / "link.txt").is_symlink()
        assert (extract_dir / "pkg" / "link.txt").read_bytes() == b"hello tar world\n"


@pytest.mark.filterwarnings("ignore::DeprecationWarning")
def test_decompress_tar_without_data_filter(tmp_path, monkeypatch):
    """Exercise the pre-3.12 tar extraction code path (without tarfile.data_filter)."""
    archive_path = tmp_path / "legacy.tar.gz"
    with tarfile.open(str(archive_path), "w:gz") as tf:
        data = b"legacy content"
        info = tarfile.TarInfo("dir/file.txt")
        info.size = len(data)
        tf.addfile(info, io.BytesIO(data))

    monkeypatch.delattr(tarfile, "data_filter", raising=False)

    extract_dir = tmp_path / "extract"
    extract_dir.mkdir()
    with _chdir(extract_dir):
        decompress = compression.decompressor_for(str(archive_path))
        decompress(str(archive_path))
    assert (extract_dir / "dir" / "file.txt").read_bytes() == b"legacy content"


def test_decompress_zip_preserves_exec_permissions(tmp_path):
    archive_path = tmp_path / "sample.zip"
    with zipfile.ZipFile(str(archive_path), "w") as zf:
        exec_info = zipfile.ZipInfo("pkg/run.sh")
        exec_info.external_attr = 0o100755 << 16
        zf.writestr(exec_info, "#!/bin/sh\necho ok\n")

        data_info = zipfile.ZipInfo("pkg/data.txt")
        data_info.external_attr = 0o100644 << 16
        zf.writestr(data_info, "plain text\n")

        dos_info = zipfile.ZipInfo("pkg/dos.txt")
        dos_info.external_attr = 0
        zf.writestr(dos_info, "from windows\n")

        dir_info = zipfile.ZipInfo("pkg/empty_dir/")
        dir_info.external_attr = 0o040755 << 16
        zf.writestr(dir_info, "")

    extract_dir = tmp_path / "extract"
    extract_dir.mkdir()
    with _chdir(extract_dir):
        decompress = compression.decompressor_for(str(archive_path))
        decompress(str(archive_path))

    run_sh = extract_dir / "pkg" / "run.sh"
    data_txt = extract_dir / "pkg" / "data.txt"
    dos_txt = extract_dir / "pkg" / "dos.txt"
    assert run_sh.read_text(encoding="utf-8") == "#!/bin/sh\necho ok\n"
    assert data_txt.read_text(encoding="utf-8") == "plain text\n"
    assert dos_txt.read_text(encoding="utf-8") == "from windows\n"
    assert (extract_dir / "pkg" / "empty_dir").is_dir()

    if sys.platform != "win32":
        assert stat.S_IMODE(run_sh.stat().st_mode) == 0o755
        assert stat.S_IMODE(data_txt.stat().st_mode) == 0o644
        assert stat.S_IMODE(dos_txt.stat().st_mode) & stat.S_IRUSR


def test_decompress_zip_explicit_extension(tmp_path):
    archive_path = tmp_path / "download_blob"
    with zipfile.ZipFile(str(archive_path), "w") as zf:
        zf.writestr("hello.txt", "explicit zip")

    extract_dir = tmp_path / "extract"
    extract_dir.mkdir()
    with _chdir(extract_dir):
        decompress = compression.decompressor_for(str(archive_path), extension=".zip")
        decompress(str(archive_path))
    assert (extract_dir / "hello.txt").read_text(encoding="utf-8") == "explicit zip"


@pytest.mark.parametrize(
    "filename,expected_out",
    [
        ("gzip_data.gz", "gzip_data"),
        ("config.gz", "config"),
        ("buzz.gz", "buzz"),
        ("Pfam-A.hmm.gz", "Pfam-A.hmm"),
    ],
)
def test_decompress_gz_preserves_filename(tmp_path, filename, expected_out):
    """Ensure .gz stripping removes only the trailing .gz suffix (fixing str.strip bug)."""
    archive_path = tmp_path / filename
    payload = b"gzip payload content\n" * 100
    with gzip.open(str(archive_path), "wb") as f:
        f.write(payload)

    extract_dir = tmp_path / "extract"
    extract_dir.mkdir()
    with _chdir(extract_dir):
        decompress = compression.decompressor_for(str(archive_path))
        decompress(str(archive_path))

    assert (extract_dir / expected_out).read_bytes() == payload
    assert archive_path.exists()


def test_decompress_bz2(tmp_path):
    archive_path = tmp_path / "benchmark_data.txt.bz2"
    payload = b"bzip2 payload content\n" * 100
    with bz2.open(str(archive_path), "wb") as f:
        f.write(payload)

    extract_dir = tmp_path / "extract"
    extract_dir.mkdir()
    with _chdir(extract_dir):
        decompress = compression.decompressor_for(str(archive_path))
        decompress(str(archive_path))

    assert (extract_dir / "benchmark_data.txt").read_bytes() == payload
    assert archive_path.exists()


def test_decompress_xz(tmp_path):
    archive_path = tmp_path / "xz_input.dat.xz"
    payload = b"lzma/xz payload content\n" * 100
    with lzma.open(str(archive_path), "wb") as f:
        f.write(payload)

    extract_dir = tmp_path / "extract"
    extract_dir.mkdir()
    with _chdir(extract_dir):
        decompress = compression.decompressor_for(str(archive_path))
        decompress(str(archive_path))

    assert (extract_dir / "xz_input.dat").read_bytes() == payload
    assert archive_path.exists()


def test_decompress_stream_explicit_extension(tmp_path):
    archive_path = tmp_path / "raw_payload"
    with gzip.open(str(archive_path), "wb") as f:
        f.write(b"explicit gz")

    extract_dir = tmp_path / "extract"
    extract_dir.mkdir()
    with _chdir(extract_dir):
        decompress = compression.decompressor_for(str(archive_path), extension=".gz")
        decompress(str(archive_path))
    assert (extract_dir / "raw_payload").read_bytes() == b"explicit gz"


def test_decompress_stream_rejects_self_overwrite(tmp_path):
    archive_path = tmp_path / "raw_payload"
    with gzip.open(str(archive_path), "wb") as f:
        f.write(b"payload")

    with _chdir(tmp_path):
        decompress = compression.decompressor_for(str(archive_path), extension="gz")
        with pytest.raises(ValueError, match="in-place"):
            decompress(str(archive_path))


@pytest.mark.parametrize(
    "ext,bad_data",
    [
        ("gz", b"not a gzip file"),
        ("bz2", b"not a bz2 file"),
        ("xz", b"not an xz file"),
    ],
)
def test_decompress_corrupt_stream_cleans_up(tmp_path, ext, bad_data):
    archive_path = tmp_path / f"corrupt.{ext}"
    archive_path.write_bytes(bad_data)

    extract_dir = tmp_path / "extract"
    extract_dir.mkdir()
    with _chdir(extract_dir):
        decompress = compression.decompressor_for(str(archive_path))
        with pytest.raises(compression.DECOMPRESSION_ERRORS):
            decompress(str(archive_path))

    assert not (extract_dir / "corrupt").exists()


def test_decompress_non_archive_raises_decompression_error(tmp_path):
    log_file = tmp_path / "test_file.log"
    log_file.write_text("just a plain log file\n", encoding="utf-8")

    extract_dir = tmp_path / "extract"
    extract_dir.mkdir()
    with _chdir(extract_dir):
        decompress = compression.decompressor_for(str(log_file), extension=".log")
        with pytest.raises(compression.DECOMPRESSION_ERRORS):
            decompress(str(log_file))


@pytest.mark.parametrize(
    "bad_member",
    [
        "../evil.txt",
        "sub/../../evil.txt",
        "/etc/passwd",
        "..\\evil.txt",
    ],
)
def test_tar_path_traversal_rejected(tmp_path, bad_member):
    archive_path = tmp_path / "evil.tar"
    with tarfile.open(str(archive_path), "w") as tf:
        data = b"pwned"
        info = tarfile.TarInfo(bad_member)
        info.size = len(data)
        tf.addfile(info, io.BytesIO(data))

    extract_dir = tmp_path / "extract"
    extract_dir.mkdir()
    with _chdir(extract_dir):
        decompress = compression.decompressor_for(str(archive_path))
        with pytest.raises(ValueError, match="Unsafe"):
            decompress(str(archive_path))

    assert not (tmp_path / "evil.txt").exists()


@pytest.mark.parametrize(
    "link_type,member_name,link_target",
    [
        (tarfile.SYMTYPE, "sub/escape", "../../outside.txt"),
        (tarfile.SYMTYPE, "abs_link", "/etc/passwd"),
        (tarfile.LNKTYPE, "hard_escape", "../outside.txt"),
        (tarfile.LNKTYPE, "abs_hard", "/etc/passwd"),
    ],
)
def test_tar_unsafe_links_rejected(tmp_path, link_type, member_name, link_target):
    archive_path = tmp_path / "evil_links.tar"
    with tarfile.open(str(archive_path), "w") as tf:
        info = tarfile.TarInfo(member_name)
        info.type = link_type
        info.linkname = link_target
        tf.addfile(info)

    extract_dir = tmp_path / "extract"
    extract_dir.mkdir()
    with _chdir(extract_dir):
        decompress = compression.decompressor_for(str(archive_path))
        with pytest.raises(ValueError, match="Unsafe"):
            decompress(str(archive_path))


@pytest.mark.parametrize(
    "bad_member",
    [
        "../evil.txt",
        "sub/../../evil.txt",
        "/etc/passwd",
        "..\\evil.txt",
    ],
)
def test_zip_path_traversal_rejected(tmp_path, bad_member):
    archive_path = tmp_path / "evil.zip"
    with zipfile.ZipFile(str(archive_path), "w") as zf:
        zf.writestr("safe.txt", "ok")
        zf.writestr(bad_member, "pwned")

    extract_dir = tmp_path / "extract"
    extract_dir.mkdir()
    with _chdir(extract_dir):
        decompress = compression.decompressor_for(str(archive_path))
        with pytest.raises(ValueError, match="Unsafe"):
            decompress(str(archive_path))

    # Validation happens before extracting any files.
    assert not (extract_dir / "safe.txt").exists()
    assert not (tmp_path / "evil.txt").exists()


def test_legacy_z_uncompress_fallback(tmp_path, monkeypatch):
    archive_path = tmp_path / "legacy.txt.Z"
    archive_path.write_bytes(b"fake-lzw")

    extract_dir = tmp_path / "extract"
    extract_dir.mkdir()

    calls = []

    def fake_run(cmd, stdout=None, check=False):
        calls.append((cmd, check))
        stdout.write(b"decompressed z data")

    monkeypatch.setattr(
        compression.shutil, "which", lambda name: "/usr/bin/gzip" if name == "gzip" else None
    )
    monkeypatch.setattr(compression.subprocess, "run", fake_run)

    with _chdir(extract_dir):
        decompress = compression.decompressor_for(str(archive_path))
        decompress(str(archive_path))

    assert calls == [(["/usr/bin/gzip", "-dc", str(archive_path)], True)]
    assert (extract_dir / "legacy.txt").read_bytes() == b"decompressed z data"


def test_legacy_z_uncompress_prefers_uncompress_and_cleans_up_on_error(tmp_path, monkeypatch):
    archive_path = tmp_path / "legacy.txt.Z"
    archive_path.write_bytes(b"fake-lzw")

    extract_dir = tmp_path / "extract"
    extract_dir.mkdir()

    calls = []

    def fake_run(cmd, stdout=None, check=False):
        calls.append((cmd, check))
        stdout.write(b"uncompress output")

    monkeypatch.setattr(
        compression.shutil,
        "which",
        lambda name: "/usr/bin/uncompress" if name == "uncompress" else "/usr/bin/gzip",
    )
    monkeypatch.setattr(compression.subprocess, "run", fake_run)

    with _chdir(extract_dir):
        decompress = compression.decompressor_for(str(archive_path))
        decompress(str(archive_path))

    assert calls == [(["/usr/bin/uncompress", "-c", str(archive_path)], True)]
    assert (extract_dir / "legacy.txt").read_bytes() == b"uncompress output"

    # Cleanup on failure
    (extract_dir / "legacy.txt").unlink()

    def fail_run(cmd, stdout=None, check=False):
        raise subprocess.CalledProcessError(1, cmd)

    monkeypatch.setattr(compression.subprocess, "run", fail_run)
    with _chdir(extract_dir):
        with pytest.raises(compression.DECOMPRESSION_ERRORS):
            decompress(str(archive_path))
    assert not (extract_dir / "legacy.txt").exists()


def test_legacy_z_missing_tools_raises(tmp_path, monkeypatch):
    archive_path = tmp_path / "legacy.txt.Z"
    archive_path.write_bytes(b"fake-lzw")
    monkeypatch.setattr(compression.shutil, "which", lambda name: None)

    decompress = compression.decompressor_for(str(archive_path))
    with pytest.raises(FileNotFoundError, match=r"\.Z"):
        decompress(str(archive_path))


def test_legacy_tar_z_fallback(tmp_path, monkeypatch):
    archive_path = tmp_path / "legacy.tar.Z"
    archive_path.write_bytes(b"fake-tar-z")

    calls = []

    def fake_run(cmd, check=False):
        calls.append((cmd, check))

    monkeypatch.setattr(
        compression.shutil, "which", lambda name: "/usr/bin/tar" if name == "tar" else None
    )
    monkeypatch.setattr(compression.subprocess, "run", fake_run)

    decompress = compression.decompressor_for(str(archive_path))
    decompress(str(archive_path))
    assert calls == [(["/usr/bin/tar", "-oxf", str(archive_path)], True)]

    # Simulate failure to confirm subprocess.CalledProcessError is in DECOMPRESSION_ERRORS.
    def fail_run(cmd, check=False):
        raise subprocess.CalledProcessError(1, cmd)

    monkeypatch.setattr(compression.subprocess, "run", fail_run)
    with pytest.raises(compression.DECOMPRESSION_ERRORS):
        decompress(str(archive_path))

    # Missing tar raises FileNotFoundError (also in DECOMPRESSION_ERRORS via OSError).
    monkeypatch.setattr(compression.shutil, "which", lambda name: None)
    with pytest.raises(FileNotFoundError, match=r"\.tar\.Z"):
        decompress(str(archive_path))
