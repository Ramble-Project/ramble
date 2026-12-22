# Copyright 2022-2026 The Ramble Authors
#
# Licensed under the Apache License, Version 2.0 <LICENSE-APACHE or
# https://www.apache.org/licenses/LICENSE-2.0> or the MIT license
# <LICENSE-MIT or https://opensource.org/licenses/MIT>, at your
# option. This file may not be copied, modified, or distributed
# except according to those terms.
"""Perform tests of the util/url functions"""

import urllib.parse

import pytest

import ramble.util.url as url_util


@pytest.mark.parametrize(
    "url,expected_scheme,expected_netloc,expected_path",
    [
        ("https://example.com/a/b.tar.gz", "https", "example.com", "/a/b.tar.gz"),
        ("http://example.com/foo", "http", "example.com", "/foo"),
        ("s3://my-bucket/path/to/obj", "s3", "my-bucket", "/path/to/obj"),
        ("gs://my-bucket/path/to/obj", "gs", "my-bucket", "/path/to/obj"),
        ("file:///tmp/my_file.txt", "file", "", "/tmp/my_file.txt"),
        ("/tmp/my_file.txt", "file", "", "/tmp/my_file.txt"),
    ],
)
def test_parse(url, expected_scheme, expected_netloc, expected_path):
    parsed = url_util.parse(url)
    assert parsed.scheme == expected_scheme
    assert parsed.netloc == expected_netloc
    assert parsed.path == expected_path
    # Re-parsing a ParseResult returns an equivalent result
    reparsed = url_util.parse(parsed)
    assert reparsed == parsed


def test_parse_invalid_format():
    with pytest.raises(ValueError, match="Invalid url format"):
        url_util.parse("not-a-valid-url")


def test_format():
    assert url_util.format("https://example.com/a/b") == "https://example.com/a/b"
    assert url_util.format("/tmp/foo") == "file:///tmp/foo"
    parsed = url_util.parse("gs://bucket/prefix/file.tgz")
    assert url_util.format(parsed) == "gs://bucket/prefix/file.tgz"


def test_local_file_path():
    assert url_util.local_file_path("file:///tmp/test.txt") == "/tmp/test.txt"
    assert url_util.local_file_path("/tmp/test.txt") == "/tmp/test.txt"
    assert url_util.local_file_path(url_util.parse("file:///tmp/test.txt")) == "/tmp/test.txt"
    assert url_util.local_file_path("https://example.com/test.txt") is None
    assert url_util.local_file_path("gs://bucket/test.txt") is None
    assert url_util.local_file_path("s3://bucket/test.txt") is None


@pytest.mark.parametrize(
    "base,components,resolve_href,expected",
    [
        ("https://example.com/a/b", ("c", "d"), False, "https://example.com/a/b/c/d"),
        ("https://example.com/a/b/", ("c/d",), False, "https://example.com/a/b/c/d"),
        ("https://example.com/a/b", ("c/d",), True, "https://example.com/a/c/d"),
        ("s3://bucket/prefix", ("sub", "file.txt"), False, "s3://bucket/prefix/sub/file.txt"),
        ("s3://bucket/a/b", ("../c",), True, "s3://bucket/c"),
        ("s3://bucket/a/b", ("https://other.com/x",), False, "https://other.com/x"),
        ("s3://bucket/a/b", ("s3://other/x/../y",), False, "s3://other/x/../y"),
        ("gs://bucket/prefix", ("index.json",), False, "gs://bucket/prefix/index.json"),
        ("oci://registry/repo", ("tag",), False, "oci://registry/repo/tag"),
        (
            "file:///tmp/deploy",
            ("configs", "ramble.yaml"),
            False,
            "file:///tmp/deploy/configs/ramble.yaml",
        ),
    ],
)
def test_join(base, components, resolve_href, expected):
    before_netloc = list(urllib.parse.uses_netloc)
    before_relative = list(urllib.parse.uses_relative)
    assert url_util.join(base, *components, resolve_href=resolve_href) == expected
    assert urllib.parse.uses_netloc == before_netloc
    assert urllib.parse.uses_relative == before_relative


@pytest.mark.parametrize(
    "url,expected",
    [
        (
            "https://host.com:443/path/to/repo.git",
            ("https", None, "host.com", 443, "/path/to/repo.git"),
        ),
        (
            "git@host.com:org/repo.git",
            (None, "git", "host.com", None, "org/repo.git"),
        ),
        (
            "ssh://user@host.com/~user/repo.git",
            ("ssh", "user", "host.com", None, "~user/repo.git"),
        ),
    ],
)
def test_parse_git_url(url, expected):
    assert url_util.parse_git_url(url) == expected


def test_parse_git_url_invalid():
    with pytest.raises(ValueError, match="bad git URL"):
        url_util.parse_git_url("not_a_git_url")

    with pytest.raises(ValueError, match="bad port in git url"):
        url_util.parse_git_url("https://host.com:notaport/org/repo.git")


def test_escape_file_url(monkeypatch):
    monkeypatch.setattr(url_util, "is_windows", False)
    assert url_util.escape_file_url(r"file://C:\foo\bar") == r"file://C:\foo\bar"

    monkeypatch.setattr(url_util, "is_windows", True)
    assert url_util.escape_file_url(r"file://C:\foo\bar") == r"file:///C:\foo\bar"


@pytest.mark.parametrize(
    "path,expected",
    [
        ("https://example.com/a.tar.gz", ("https://example.com/a.tar.gz", "")),
        ("https://example.com/a.tar.gz?raw=true", ("https://example.com/a.tar.gz", "?raw=true")),
        ("https://example.com/a.tar.gz#sec", ("https://example.com/a.tar.gz", "#sec")),
        (
            "https://example.com/a.tar.gz?k=v#sec",
            ("https://example.com/a.tar.gz", "?k=v#sec"),
        ),
        ("http://[::1", ("http://[::1", "")),
    ],
)
def test_strip_query_and_fragment(path, expected):
    assert url_util.strip_query_and_fragment(path) == expected


@pytest.mark.parametrize(
    "path,expected",
    [
        (
            "https://github.com/org/repo/blob/main/pkg_v2.0.7.tgz?raw=true",
            ("https://github.com/org/repo/blob/main/pkg_v2.0.7", "tgz", "?raw=true"),
        ),
        (
            "http://www.apache.org/dyn/closer.cgi?path=/pkg/1.2.0/pkg-1.2.0.tar.gz",
            ("http://www.apache.org/dyn/closer.cgi?path=/pkg/1.2.0/pkg-1.2.0", "tar.gz", ""),
        ),
        (
            "https://sourceforge.net/projects/glew/files/glew/2.0.0/glew-2.0.0.tgz/download",
            (
                "https://sourceforge.net/projects/glew/files/glew/2.0.0/glew-2.0.0",
                "tgz",
                "/download",
            ),
        ),
        (
            "https://example.com/no-extension",
            ("https://example.com/no-extension", "", ""),
        ),
    ],
)
def test_split_url_extension(path, expected):
    assert url_util.split_url_extension(path) == expected


@pytest.mark.parametrize(
    "path,expected",
    [
        ("https://github.com/org/repo/tarball/v1.0", "tar.gz"),
        ("https://github.com/org/repo/zipball/v1.0", "zip"),
        ("https://example.com/archive-1.0.tar.bz2", "tar.bz2"),
        ("https://example.com/archive-1.0.tgz?raw=true", "tgz"),
        ("https://sourceforge.net/projects/foo/files/foo-1.0.tar.xz/download", "tar.xz"),
        ("https://example.com/plainfile", ""),
    ],
)
def test_determine_url_file_extension(path, expected):
    assert url_util.determine_url_file_extension(path) == expected
