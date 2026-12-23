# Copyright 2022-2026 The Ramble Authors
#
# Licensed under the Apache License, Version 2.0 <LICENSE-APACHE or
# https://www.apache.org/licenses/LICENSE-2.0> or the MIT license
# <LICENSE-MIT or https://opensource.org/licenses/MIT>, at your
# option. This file may not be copied, modified, or distributed
# except according to those terms.
"""Tests for ramble.util.s3."""

import builtins
import io
import os
import sys
import types
import urllib.parse
import urllib.request

import pytest

import ramble.config
import ramble.fetch_strategy
import ramble.stage
import ramble.util.s3 as s3_util
from ramble.util.web import RambleWebError


class FakeClientError(Exception):
    def __init__(self, code, message="mock s3 error"):
        super().__init__(f"{code}: {message}")
        self.response = {"Error": {"Code": code, "Message": message}}


class FakeStreamingBody:
    """Mimics botocore.response.StreamingBody (only read(amt=None), close, __iter__)."""

    def __init__(self, data):
        self._buf = io.BytesIO(data)
        self.closed = False

    def read(self, amt=None):
        if amt is None:
            return self._buf.read()
        return self._buf.read(amt)

    def __iter__(self):
        return iter(self._buf)

    def close(self):
        self.closed = True
        self._buf.close()


class FakeS3Client:
    ClientError = FakeClientError

    def __init__(self, objects=None, errors=None):
        self.objects = dict(objects or {})
        self.errors = dict(errors or {})
        self.calls = []

    def get_object(self, Bucket, Key):
        self.calls.append((Bucket, Key))
        if (Bucket, Key) in self.errors:
            raise self.errors[(Bucket, Key)]
        if (Bucket, Key) not in self.objects:
            raise FakeClientError("NoSuchKey")
        data, headers = self.objects[(Bucket, Key)]
        return {
            "Body": FakeStreamingBody(data),
            "ResponseMetadata": {"HTTPHeaders": headers, "HTTPStatusCode": 200},
        }


def _install_fake_boto(monkeypatch, has_credentials=True):
    recorded = {}

    fake_boto3 = types.ModuleType("boto3")
    fake_botocore = types.ModuleType("botocore")
    fake_botocore_client = types.ModuleType("botocore.client")
    fake_botocore_exc = types.ModuleType("botocore.exceptions")

    unsigned_sentinel = object()

    class FakeConfig:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

    class FakeClient:
        def __init__(self, service_name, **kwargs):
            self.service_name = service_name
            self.client_kwargs = kwargs

    class FakeSession:
        def __init__(self, **kwargs):
            recorded["session_kwargs"] = kwargs

        def get_credentials(self):
            return object() if has_credentials else None

        def client(self, service_name, **kwargs):
            recorded["service_name"] = service_name
            recorded["client_kwargs"] = kwargs
            return FakeClient(service_name, **kwargs)

    fake_boto3.Session = FakeSession  # type: ignore[attr-defined]
    fake_botocore.UNSIGNED = unsigned_sentinel  # type: ignore[attr-defined]
    fake_botocore_client.Config = FakeConfig  # type: ignore[attr-defined]
    fake_botocore_exc.ClientError = FakeClientError  # type: ignore[attr-defined]

    monkeypatch.setitem(sys.modules, "boto3", fake_boto3)
    monkeypatch.setitem(sys.modules, "botocore", fake_botocore)
    monkeypatch.setitem(sys.modules, "botocore.client", fake_botocore_client)
    monkeypatch.setitem(sys.modules, "botocore.exceptions", fake_botocore_exc)

    return recorded, unsigned_sentinel


def test_get_mirror_connection_reads_ramble_mirrors(mutable_config):
    mirrors_cfg = {
        "s3_split": {
            "fetch": {"url": "s3://my-bucket", "profile": "read-only"},
            "push": {
                "url": "s3://my-bucket",
                "profile": "read-write",
                "endpoint_url": "s3.internal:9000",
            },
        },
        "s3_plain": "s3://plain-bucket",
        "s3_prefix": {
            "fetch": {"url": "s3://pref-bucket/sub", "access_token": "tok"},
            "push": {"url": "s3://pref-bucket/sub", "access_token": "tok"},
        },
    }
    with ramble.config.override("mirrors", mirrors_cfg):
        push_conn = s3_util.get_mirror_connection("s3://my-bucket/path/to/file.tar.gz")
        assert push_conn["profile"] == "read-write"

        fetch_conn = s3_util.get_mirror_connection(
            "s3://my-bucket/path/to/file.tar.gz", url_type="fetch"
        )
        assert fetch_conn["profile"] == "read-only"

        # Plain string mirror yields empty dict
        assert s3_util.get_mirror_connection("s3://plain-bucket/file.txt") == {}

        # Prefix mirror matches under prefix but not sibling or similar bucket names
        assert s3_util.get_mirror_connection("s3://pref-bucket/sub/a.tgz") == {
            "url": "s3://pref-bucket/sub",
            "access_token": "tok",
        }
        assert s3_util.get_mirror_connection("s3://pref-bucket/other/a.tgz") == {}
        assert s3_util.get_mirror_connection("s3://my-bucket-2/file.txt") == {}

    with pytest.raises(ValueError, match="Can not create S3 session"):
        s3_util.get_mirror_connection("https://example.com/file")


def test_get_mirror_s3_connection_info_reads_ramble_config(monkeypatch, mutable_config):
    monkeypatch.delenv("S3_ENDPOINT_URL", raising=False)

    with ramble.config.override("config:verify_ssl", False):
        conn_args, client_args = s3_util.get_mirror_s3_connection_info(
            {
                "access_token": "tok",
                "access_pair": ("key_id", "secret_key"),
                "profile": "my-prof",
                "endpoint_url": "minio.local:9000",
            }
        )
        assert conn_args == {
            "aws_session_token": "tok",
            "aws_access_key_id": "key_id",
            "aws_secret_access_key": "secret_key",
            "profile_name": "my-prof",
        }
        assert client_args == {
            "use_ssl": False,
            "endpoint_url": "https://minio.local:9000",
        }

    # S3_ENDPOINT_URL environment variable overrides mirror endpoint_url
    monkeypatch.setenv("S3_ENDPOINT_URL", "http://env-endpoint:9000")
    with ramble.config.override("config:verify_ssl", True):
        conn_args, client_args = s3_util.get_mirror_s3_connection_info(
            {"endpoint_url": "https://mirror-endpoint"}
        )
        assert conn_args == {}
        assert client_args == {
            "use_ssl": True,
            "endpoint_url": "http://env-endpoint:9000",
        }


def test_create_s3_session_missing_boto3_raises_web_error(monkeypatch):
    real_import = builtins.__import__

    def _blocked_import(name, *args, **kwargs):
        if name in ("boto3", "botocore") or name.startswith("botocore."):
            raise ImportError("No module named 'boto3'")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", _blocked_import)

    with pytest.raises(RambleWebError, match="boto3 python module is missing"):
        s3_util.create_s3_session("s3://my-bucket/key")


def test_create_s3_session_authenticated_and_anonymous(monkeypatch, mutable_config):
    with pytest.raises(ValueError, match="Can not create S3 session"):
        s3_util.create_s3_session("gs://my-bucket/key")

    recorded, _ = _install_fake_boto(monkeypatch, has_credentials=True)
    client = s3_util.create_s3_session("s3://my-bucket/key", connection={"profile": "dev"})
    assert client.ClientError is FakeClientError
    assert recorded["session_kwargs"] == {"profile_name": "dev"}
    assert "config" not in recorded["client_kwargs"]

    recorded_anon, unsigned_sentinel = _install_fake_boto(monkeypatch, has_credentials=False)
    client_anon = s3_util.create_s3_session("s3://my-bucket/key")
    assert client_anon.ClientError is FakeClientError
    assert recorded_anon["client_kwargs"]["config"].kwargs == {
        "signature_version": unsigned_sentinel
    }


def test_s3_open_direct_and_index_fallback(monkeypatch):
    client = FakeS3Client(
        objects={
            ("my-bucket", "file.txt"): (b"hello world", {"content-type": "text/plain"}),
            ("my-bucket", "dir/index.html"): (b"<h1>index</h1>", {"content-type": "text/html"}),
            ("my-bucket", "index.html"): (b"<h1>root</h1>", {"content-type": "text/html"}),
        }
    )
    session_calls = []

    def _make_session(url, connection=None):
        session_calls.append(url)
        return client

    monkeypatch.setattr(s3_util, "create_s3_session", _make_session)
    monkeypatch.setattr(s3_util, "get_mirror_connection", lambda url, url_type="push": {})

    for target in (
        "s3://my-bucket/file.txt",
        urllib.parse.urlparse("s3://my-bucket/file.txt"),
        urllib.request.Request("s3://my-bucket/file.txt"),
    ):
        with s3_util.s3_open(target) as resp:
            assert resp.geturl() == "s3://my-bucket/file.txt"
            assert resp.getcode() == 200
            assert resp.headers == {"content-type": "text/plain"}
            assert resp.read(5) == b"hello"
            assert resp.read() == b" world"

    # NoSuchKey -> dir/index.html fallback (creates session only ONCE)
    session_calls.clear()
    client.calls.clear()
    with s3_util.s3_open("s3://my-bucket/dir") as resp:
        assert resp.geturl() == "s3://my-bucket/dir"
        assert resp.read() == b"<h1>index</h1>"
    assert len(session_calls) == 1
    assert client.calls == [("my-bucket", "dir"), ("my-bucket", "dir/index.html")]

    # Trailing slash avoids double slash
    client.calls.clear()
    with s3_util.s3_open("s3://my-bucket/dir/") as resp:
        assert resp.read() == b"<h1>index</h1>"
    assert client.calls == [("my-bucket", "dir/"), ("my-bucket", "dir/index.html")]

    # Bucket root falls back to index.html
    client.calls.clear()
    with s3_util.s3_open("s3://my-bucket") as resp:
        assert resp.read() == b"<h1>root</h1>"
    assert client.calls == [("my-bucket", ""), ("my-bucket", "index.html")]


def test_s3_open_error_handling(monkeypatch):
    client = FakeS3Client(
        errors={
            ("my-bucket", "forbidden"): FakeClientError("AccessDenied", "denied"),
            ("my-bucket", "dir/index.html"): FakeClientError("AccessDenied", "index denied"),
        }
    )
    monkeypatch.setattr(s3_util, "create_s3_session", lambda url, connection=None: client)
    monkeypatch.setattr(s3_util, "get_mirror_connection", lambda url, url_type="push": {})

    # Both key and key/index.html missing -> raises RambleWebError from original NoSuchKey
    with pytest.raises(RambleWebError, match="S3 object not found") as exc_info:
        s3_util.s3_open("s3://my-bucket/missing")
    assert isinstance(exc_info.value.__cause__, FakeClientError)
    assert exc_info.value.__cause__.response["Error"]["Code"] == "NoSuchKey"

    # Key missing, fallback hits AccessDenied -> raises RambleWebError from err2
    with pytest.raises(RambleWebError, match="index denied") as exc_info2:
        s3_util.s3_open("s3://my-bucket/dir")
    assert isinstance(exc_info2.value.__cause__, FakeClientError)
    assert exc_info2.value.__cause__.response["Error"]["Code"] == "AccessDenied"

    # Non-NoSuchKey error fails immediately without fallback
    client.calls.clear()
    with pytest.raises(RambleWebError, match="denied"):
        s3_util.s3_open("s3://my-bucket/forbidden")
    assert client.calls == [("my-bucket", "forbidden")]


def test_s3fetchstrategy_download(tmpdir, monkeypatch):
    payload = b"archive-bytes"
    client = FakeS3Client(
        objects={
            ("mock-bucket", "inputs/archive.tar.gz"): (
                payload,
                {"content-type": "application/gzip"},
            )
        }
    )
    monkeypatch.setattr(s3_util, "create_s3_session", lambda url, connection=None: client)
    monkeypatch.setattr(s3_util, "get_mirror_connection", lambda url, url_type="push": {})

    testpath = str(tmpdir)
    fetcher = ramble.fetch_strategy.S3FetchStrategy(url="s3://mock-bucket/inputs/archive.tar.gz")
    with ramble.stage.InputStage(fetcher, name="test", path=testpath):
        fetcher.fetch()
        downloaded = os.path.join(testpath, "archive.tar.gz")
        assert os.path.exists(downloaded)
        with open(downloaded, "rb") as f:
            assert f.read() == payload
