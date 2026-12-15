# Copyright 2022-2026 The Ramble Authors
#
# Licensed under the Apache License, Version 2.0 <LICENSE-APACHE or
# https://www.apache.org/licenses/LICENSE-2.0> or the MIT license
# <LICENSE-MIT or https://opensource.org/licenses/MIT>, at your
# option. This file may not be copied, modified, or distributed
# except according to those terms.

"""Utility functions for parsing, formatting, and manipulating URLs."""

import re
import sys
import urllib.parse
from typing import Any, Optional, Tuple, Union

import ramble.util.compression as comp
from ramble.util.logger import logger
from ramble.util.path import (
    canonicalize_path,
    convert_to_platform_path,
    convert_to_posix_path,
)

is_windows = sys.platform == "win32"

_CUSTOM_HTTP_LIKE_SCHEMES = frozenset({"s3", "gs", "oci"})


def local_file_path(url: Union[str, urllib.parse.ParseResult]) -> Optional[str]:
    """Get a local file path from a url.

    If url is a file:// URL, return the absolute path to the local
    file or directory referenced by it.  Otherwise, return None.
    """
    if isinstance(url, str):
        url = parse(url)

    if url.scheme == "file":
        if is_windows:
            pth = convert_to_platform_path(url.netloc + url.path)
            if re.search(r"^\\[A-Za-z]:", pth):
                pth = pth.lstrip("\\")
            return pth
        return url.path

    return None


def parse(
    url: Union[str, urllib.parse.ParseResult], scheme: str = "file"
) -> urllib.parse.ParseResult:
    """Parse a url.

    For file:// URLs, the netloc and path components are concatenated and
    passed through ramble.util.path.canonicalize_path().

    Otherwise, the returned value is the same as urllib's urlparse() with
    allow_fragments=False.
    """
    # guarantee a value passed in is of proper url format. Guarantee
    # allows for easier string manipulation across platforms
    if isinstance(url, str):
        require_url_format(url)
        url = escape_file_url(url)
    url_obj = (
        urllib.parse.urlparse(url, scheme=scheme, allow_fragments=False)
        if isinstance(url, str)
        else url
    )

    scheme, netloc, path, params, query, _ = url_obj

    scheme = (scheme or "file").lower()

    if scheme == "file":
        # (The user explicitly provides the file:// scheme.)
        #   examples:
        #     file://C:\\a\\b\\c
        #     file://X:/a/b/c
        path = canonicalize_path(netloc + path)
        path = re.sub(r"^/+", "/", path)
        netloc = ""

        drive_ltr_lst = re.findall(r"[A-Za-z]:\\", path)
        is_win_path = bool(drive_ltr_lst)
        if is_windows and is_win_path:
            drive_ltr = drive_ltr_lst[0].strip("\\")
            path = re.sub(r"[\\]*" + drive_ltr, "", path)
            netloc = "/" + drive_ltr.strip("\\")

    if is_windows:
        path = convert_to_posix_path(path)

    return urllib.parse.ParseResult(
        scheme=scheme,
        netloc=netloc,
        path=path,
        params=params,
        query=query,
        fragment="",
    )


def format(parsed_url: Union[str, urllib.parse.ParseResult]) -> str:
    """Format a URL string

    Returns a canonicalized format of the given URL as a string.
    """
    if isinstance(parsed_url, str):
        parsed_url = parse(parsed_url)

    return parsed_url.geturl()


def join(base: str, *components: str, resolve_href: bool = False, **kwargs: Any) -> str:
    """Convenience wrapper around ``urllib.parse.urljoin``, with a few differences:
    1. By default resolve_href=False, which makes the function like os.path.join: for example
    https://example.com/a/b + c/d = https://example.com/a/b/c/d. If resolve_href=True, the
    behavior is how a browser would resolve the URL: https://example.com/a/c/d.
    2. s3://, gs://, oci:// URLs are joined like http:// URLs.
    3. It accepts multiple components for convenience. Note that components[1:] are treated as
    literal path components and appended to components[0] separated by slashes."""
    # Ensure a trailing slash in the path component of the base URL to get os.path.join-like
    # behavior instead of web browser behavior.
    parsed = urllib.parse.urlparse(base)
    if not resolve_href and not parsed.path.endswith("/"):
        parsed = parsed._replace(path=f"{parsed.path}/")
        base = parsed.geturl()

    rel = "/".join(components)
    if parsed.scheme in _CUSTOM_HTTP_LIKE_SCHEMES:
        rel_parsed = urllib.parse.urlparse(rel)
        if rel_parsed.scheme and rel_parsed.scheme != parsed.scheme:
            return urllib.parse.urljoin(base, rel, **kwargs)
        http_base = "http:" + base[len(parsed.scheme) + 1 :]
        http_rel = (
            "http:" + rel[len(rel_parsed.scheme) + 1 :]
            if rel_parsed.scheme == parsed.scheme
            else rel
        )
        joined = urllib.parse.urljoin(http_base, http_rel, **kwargs)
        return f"{parsed.scheme}:{joined[len('http:'):]}"

    return urllib.parse.urljoin(base, rel, **kwargs)


git_re = (
    r"^(?:([a-z]+)://)?"  # 1. optional scheme
    r"(?:([^@]+)@)?"  # 2. optional user
    r"([^:/~]+)?"  # 3. optional hostname
    r"(?(1)(?::([^:/]+))?|:)"  # 4. :<optional port> if scheme else :
    r"(.*[^/])/?$"  # 5. path
)


def parse_git_url(
    url: str,
) -> Tuple[Optional[str], Optional[str], Optional[str], Optional[int], str]:
    """Parse git URL into components.

    This parses URLs that look like:

    * ``https://host.com:443/path/to/repo.git``, or
    * ``git@host.com:path/to/repo.git``

    Anything not matching those patterns is likely a local
    file or invalid.

    Returned components are as follows (optional values can be ``None``):

    1. ``scheme`` (optional): git, ssh, http, https
    2. ``user`` (optional): ``git@`` for github, username for http or ssh
    3. ``hostname``: domain of server
    4. ``port`` (optional): port on server
    5. ``path``: path on the server, e.g. spack/spack

    Returns:
        (tuple): tuple containing URL components as above

    Raises ``ValueError`` for invalid URLs.
    """
    match = re.match(git_re, url)
    if not match:
        raise ValueError(f"bad git URL: {url}")

    # initial parse
    scheme, user, hostname, port_str, path = match.groups()

    # special handling for ~ paths (they're never absolute)
    if path.startswith("/~"):
        path = path[1:]

    port: Optional[int] = None
    if port_str is not None:
        try:
            port = int(port_str)
        except ValueError as err:
            raise ValueError(f"bad port in git url: {url}") from err

    return (scheme, user, hostname, port, path)


def require_url_format(url: str) -> None:
    ut = re.search(r"^(file://|http://|https://|ftp://|s3://|gs://|ssh://|git://|/)", url)
    if not ut:
        raise ValueError(f"Invalid url format from url: {url}")


def escape_file_url(url: str) -> str:
    drive_ltr = re.findall(r"[A-Za-z]:\\", url)
    if is_windows and drive_ltr:
        url = url.replace(drive_ltr[0], "/" + drive_ltr[0])

    return url


def strip_query_and_fragment(path: str) -> Tuple[str, str]:
    try:
        components = urllib.parse.urlsplit(path)
        stripped = (components.scheme, components.netloc, components.path, "", "")

        query, frag = components.query, components.fragment
        suffix = ""
        if query:
            suffix += "?" + query
        if frag:
            suffix += "#" + frag

        return (urllib.parse.urlunsplit(stripped), suffix)

    except ValueError:
        logger.debug(f"Got error parsing path {path}")
        return (path, "")  # Ignore URL parse errors here


def split_url_extension(path: str) -> Tuple[str, str, str]:
    """Some URLs have a query string, e.g.:

    1. https://github.com/losalamos/CLAMR/blob/packages/PowerParser_v2.0.7.tgz?raw=true
    2. http://www.apache.org/dyn/closer.cgi?path=/cassandra/1.2.0/apache-cassandra-1.2.0-rc2-bin.tar.gz
    3. https://gitlab.kitware.com/vtk/vtk/repository/archive.tar.bz2?ref=v7.0.0

    In (1), the query string needs to be stripped to get at the
    extension, but in (2) & (3), the filename is IN a single final query
    argument.

    This strips the URL into three pieces: ``prefix``, ``ext``, and ``suffix``.
    The suffix contains anything that was stripped off the URL to
    get at the file extension.  In (1), it will be ``'?raw=true'``, but
    in (2), it will be empty. In (3) the suffix is a parameter that follows
    after the file extension, e.g.:

    1. ``('https://github.com/losalamos/CLAMR/blob/packages/PowerParser_v2.0.7', 'tgz', '?raw=true')``
    2. ``('http://www.apache.org/dyn/closer.cgi?path=/cassandra/1.2.0/apache-cassandra-1.2.0-rc2-bin', 'tar.gz', '')``
    3. ``('https://gitlab.kitware.com/vtk/vtk/repository/archive', 'tar.bz2', '?ref=v7.0.0')``
    """
    prefix, ext, suffix = path, "", ""

    # Strip off sourceforge download suffix.
    # e.g. https://sourceforge.net/projects/glew/files/glew/2.0.0/glew-2.0.0.tgz/download
    match = re.search(r"(.*(?:sourceforge\.net|sf\.net)/.*)(/download)$", path)
    if match:
        prefix, suffix = match.groups()

    found_ext = comp.extension(prefix)
    if found_ext is not None:
        ext = found_ext
        prefix = comp.strip_extension(prefix)
    else:
        prefix, suf = strip_query_and_fragment(prefix)
        suffix = suf + suffix
        found_ext = comp.extension(prefix)
        if found_ext is not None:
            ext = found_ext
            prefix = comp.strip_extension(prefix)

    return prefix, ext, suffix


def determine_url_file_extension(path: str) -> str:
    """This returns the type of archive a URL refers to.  This is
    sometimes confusing because of URLs like:

    (1) https://github.com/petdance/ack/tarball/1.93_02

    Where the URL doesn't actually contain the filename.  We need
    to know what type it is so that we can appropriately name files
    in mirrors.
    """
    match = re.search(r"github.com/.+/(zip|tar)ball/", path)
    if match:
        if match.group(1) == "zip":
            return "zip"
        elif match.group(1) == "tar":
            return "tar.gz"

    _, ext, _ = split_url_extension(path)
    return ext
