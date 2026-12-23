# Copyright 2022-2026 The Ramble Authors
#
# Licensed under the Apache License, Version 2.0 <LICENSE-APACHE or
# https://www.apache.org/licenses/LICENSE-2.0> or the MIT license
# <LICENSE-MIT or https://opensource.org/licenses/MIT>, at your
# option. This file may not be copied, modified, or distributed
# except according to those terms.

"""Amazon S3 utilities for Ramble."""

import os
import urllib.parse
import urllib.request
from typing import Any, Dict, Optional, Tuple, Union

import ramble.config
from ramble.util.web import CloudResponse, RambleWebError


def _parse_s3_url(url: Union[str, urllib.parse.ParseResult]) -> urllib.parse.ParseResult:
    parsed = urllib.parse.urlparse(url, allow_fragments=False) if isinstance(url, str) else url
    if parsed.scheme != "s3":
        raise ValueError(f"Can not create S3 session from URL with scheme: {parsed.scheme}")
    return parsed


def _parse_s3_endpoint_url(endpoint_url: str) -> str:
    if "://" not in endpoint_url:
        return f"https://{endpoint_url}"
    return endpoint_url


def get_mirror_connection(
    url: Union[str, urllib.parse.ParseResult], url_type: str = "push"
) -> Dict[str, Any]:
    """Look up S3 connection metadata from configured Ramble mirrors."""
    import ramble.mirror

    parsed = _parse_s3_url(url)
    full_url = parsed.geturl().rstrip("/")
    connection: Dict[str, Any] = {}
    for mirror in ramble.mirror.MirrorCollection().values():
        target_url = (mirror.fetch_url if url_type == "fetch" else mirror.push_url).rstrip("/")
        if target_url and (full_url == target_url or full_url.startswith(target_url + "/")):
            entry = mirror.to_dict().get(url_type)
            if isinstance(entry, dict):
                connection = entry
    return connection


def get_mirror_s3_connection_info(
    connection: Optional[Dict[str, Any]] = None,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Build boto3 Session and S3 client kwargs from mirror config and environment."""
    s3_connection: Dict[str, Any] = {}

    is_dict = bool(connection and isinstance(connection, dict))
    if is_dict and connection is not None:
        if connection.get("access_token"):
            s3_connection["aws_session_token"] = connection["access_token"]
        if connection.get("access_pair"):
            s3_connection["aws_access_key_id"] = connection["access_pair"][0]
            s3_connection["aws_secret_access_key"] = connection["access_pair"][1]
        if connection.get("profile"):
            s3_connection["profile_name"] = connection["profile"]

    s3_client_args: Dict[str, Any] = {"use_ssl": ramble.config.get("config:verify_ssl")}

    endpoint_url = os.environ.get("S3_ENDPOINT_URL")
    if endpoint_url:
        s3_client_args["endpoint_url"] = _parse_s3_endpoint_url(endpoint_url)
    elif is_dict and connection is not None and connection.get("endpoint_url"):
        s3_client_args["endpoint_url"] = _parse_s3_endpoint_url(connection["endpoint_url"])

    return s3_connection, s3_client_args


def create_s3_session(
    url: Union[str, urllib.parse.ParseResult],
    connection: Optional[Dict[str, Any]] = None,
) -> Any:
    """Create a boto3 S3 client for the given ``s3://`` URL."""
    _parse_s3_url(url)

    try:
        from boto3 import Session
        from botocore.exceptions import ClientError
    except ImportError as ex:
        raise RambleWebError(
            f"boto3 python module is missing ({ex}). "
            "Please install it to use the s3:// backend."
        ) from ex

    s3_connection, s3_client_args = get_mirror_s3_connection_info(connection)

    session = Session(**s3_connection)
    if not session.get_credentials():
        from botocore import UNSIGNED
        from botocore.client import Config

        s3_client_args["config"] = Config(signature_version=UNSIGNED)

    client = session.client("s3", **s3_client_args)
    client.ClientError = ClientError
    return client


def s3_open(
    url_or_req: Union[str, urllib.parse.ParseResult, urllib.request.Request],
) -> CloudResponse:
    """Open a reader stream to an object in S3 (falling back to ``index.html`` on NoSuchKey)."""
    raw_url: Union[str, urllib.parse.ParseResult]
    if hasattr(url_or_req, "get_full_url"):
        raw_url = url_or_req.get_full_url()  # type: ignore[union-attr]
    else:
        raw_url = url_or_req  # type: ignore[assignment]

    parsed = _parse_s3_url(raw_url)
    orig_url = parsed.geturl()
    bucket = parsed.netloc
    key = parsed.path.lstrip("/")

    s3 = create_s3_session(parsed, connection=get_mirror_connection(parsed, url_type="fetch"))

    try:
        obj = s3.get_object(Bucket=bucket, Key=key)
    except s3.ClientError as err:
        if err.response.get("Error", {}).get("Code") == "NoSuchKey":
            index_key = f"{key.rstrip('/')}/index.html" if key else "index.html"
            try:
                obj = s3.get_object(Bucket=bucket, Key=index_key)
            except s3.ClientError as err2:
                if err2.response.get("Error", {}).get("Code") == "NoSuchKey":
                    raise RambleWebError(f"S3 object not found: {orig_url}") from err
                raise RambleWebError(f"Failed to read S3 object {orig_url}: {err2}") from err2
        else:
            raise RambleWebError(f"Failed to read S3 object {orig_url}: {err}") from err

    metadata = obj.get("ResponseMetadata", {})
    headers = metadata.get("HTTPHeaders", {})
    code = metadata.get("HTTPStatusCode", 200)
    return CloudResponse(obj["Body"], headers, orig_url, code=code)
