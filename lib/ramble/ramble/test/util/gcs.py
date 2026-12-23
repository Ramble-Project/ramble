# Copyright 2022-2026 The Ramble Authors
#
# Licensed under the Apache License, Version 2.0 <LICENSE-APACHE or
# https://www.apache.org/licenses/LICENSE-2.0> or the MIT license
# <LICENSE-MIT or https://opensource.org/licenses/MIT>, at your
# option. This file may not be copied, modified, or distributed
# except according to those terms.
"""Tests for ramble.util.gcs."""

import builtins
import contextlib
import io
import os
import types
import urllib.parse
import urllib.request

import pytest

import ramble.util.gcs as gcs_util
from ramble.util.web import RambleWebError


class FakeNotFound(Exception):
    pass


class FakeBlob:
    def __init__(self, name, data=b"hello", content_type="application/octet-stream", exists=True):
        self.name = name
        self.data = data
        self.content_type = content_type
        self.content_encoding = "gzip"
        self.content_language = "en"
        self.md5_hash = "abc123"
        self._exists = exists
        self.uploaded_from = None
        self.deleted = False

    def exists(self):
        return self._exists

    def open(self, mode="rb"):
        assert mode == "rb"
        return io.BytesIO(self.data)

    def upload_from_filename(self, filename):
        self.uploaded_from = filename

    def delete(self):
        self.deleted = True


class FakeBucket:
    def __init__(self, name, blobs=None):
        self.name = name
        self.blobs = dict(blobs or {})

    def blob(self, blob_path):
        if blob_path not in self.blobs:
            self.blobs[blob_path] = FakeBlob(blob_path, exists=False)
        return self.blobs[blob_path]

    def get_blob(self, blob_path):
        blob = self.blobs.get(blob_path)
        return blob if blob and blob.exists() else None

    def list_blobs(self, prefix=""):
        return [b for name, b in self.blobs.items() if name.startswith(prefix)]


class FakeClient:
    def __init__(self, buckets=None):
        self.buckets = dict(buckets or {})
        self.created_buckets = []
        self.batch_count = 0

    def bucket(self, name):
        return self.buckets.get(name)

    def create_bucket(self, name):
        self.created_buckets.append(name)
        b = FakeBucket(name)
        self.buckets[name] = b
        return b

    @contextlib.contextmanager
    def batch(self):
        self.batch_count += 1
        yield


def test_gcs_client_missing_dependency_raises_web_error(monkeypatch):
    real_import = builtins.__import__

    def _blocked_import(name, *args, **kwargs):
        if name == "google.auth" or name.startswith("google.cloud"):
            raise ImportError("No module named 'google'")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", _blocked_import)

    with pytest.raises(RambleWebError, match="google-cloud-storage python module is missing"):
        gcs_util.gcs_client()


def test_gcs_client_sets_mtls_workaround(monkeypatch):
    monkeypatch.delenv("GCE_METADATA_MTLS_MODE", raising=False)
    captured = {}

    fake_google = types.ModuleType("google")
    fake_auth = types.ModuleType("google.auth")
    fake_cloud = types.ModuleType("google.cloud")
    fake_storage = types.ModuleType("google.cloud.storage")

    def _default_auth():
        captured["mtls_during_auth"] = os.environ.get("GCE_METADATA_MTLS_MODE")
        return ("creds", "proj-1")

    def _make_client(project, credentials):
        captured["project"] = project
        captured["credentials"] = credentials
        return "fake-client"

    fake_auth.default = _default_auth  # type: ignore[attr-defined]
    fake_storage.Client = _make_client  # type: ignore[attr-defined]
    fake_google.auth = fake_auth  # type: ignore[attr-defined]
    fake_google.cloud = fake_cloud  # type: ignore[attr-defined]
    fake_cloud.storage = fake_storage  # type: ignore[attr-defined]

    monkeypatch.setitem(__import__("sys").modules, "google", fake_google)
    monkeypatch.setitem(__import__("sys").modules, "google.auth", fake_auth)
    monkeypatch.setitem(__import__("sys").modules, "google.cloud", fake_cloud)
    monkeypatch.setitem(__import__("sys").modules, "google.cloud.storage", fake_storage)

    assert gcs_util.gcs_client() == "fake-client"
    assert captured == {
        "mtls_during_auth": "none",
        "project": "proj-1",
        "credentials": "creds",
    }

    # Respects pre-existing GCE_METADATA_MTLS_MODE value
    monkeypatch.setenv("GCE_METADATA_MTLS_MODE", "strict")
    gcs_util.gcs_client()
    assert os.environ["GCE_METADATA_MTLS_MODE"] == "strict"


def test_gcs_bucket_invalid_scheme_and_empty_path():
    client = FakeClient()
    with pytest.raises(ValueError, match="Expected a gs:// URL"):
        gcs_util.GCSBucket("s3://bucket/path", client=client)

    bucket = gcs_util.GCSBucket("gs://my-bucket", client=client)
    assert bucket.name == "my-bucket"
    assert bucket.prefix == ""

    bucket_slash = gcs_util.GCSBucket("gs://my-bucket/", client=client)
    assert bucket_slash.prefix == ""

    bucket_pref = gcs_util.GCSBucket("gs://my-bucket/a/b", client=client)
    assert bucket_pref.prefix == "a/b"


def test_gcs_bucket_exists_not_found_raises_web_error(monkeypatch):
    class MissingBucketClient:
        def bucket(self, name):
            raise FakeNotFound(f"bucket {name} missing")

    monkeypatch.setattr(gcs_util, "_not_found_errors", lambda: (FakeNotFound,))

    bucket = gcs_util.GCSBucket("gs://missing-bucket", client=MissingBucketClient())
    with pytest.raises(RambleWebError, match="Failed check for bucket missing-bucket"):
        bucket.exists()


def test_gcs_bucket_get_all_blobs_and_destroy(monkeypatch):
    b1 = FakeBlob("prefix/top.txt")
    b2 = FakeBlob("prefix/sub/deep.txt")
    fake_bucket = FakeBucket("my-bucket", blobs={b1.name: b1, b2.name: b2})
    client = FakeClient(buckets={"my-bucket": fake_bucket})

    bucket = gcs_util.GCSBucket("gs://my-bucket/prefix", client=client)
    assert sorted(bucket.get_all_blobs(recursive=True, relative=True)) == [
        "sub/deep.txt",
        "top.txt",
    ]
    assert bucket.get_all_blobs(recursive=False, relative=True) == ["top.txt"]
    assert sorted(bucket.get_all_blobs(recursive=True, relative=False)) == [
        "prefix/sub/deep.txt",
        "prefix/top.txt",
    ]

    bucket.destroy(recursive=True)
    assert client.batch_count == 1
    assert b1.deleted and b2.deleted

    # Empty-prefix bucket listing
    root_b1 = FakeBlob("top.txt")
    root_b2 = FakeBlob("nested/file.txt")
    root_client = FakeClient(
        buckets={
            "root-bucket": FakeBucket(
                "root-bucket", {root_b1.name: root_b1, root_b2.name: root_b2}
            )
        }
    )
    root_bucket = gcs_util.GCSBucket("gs://root-bucket", client=root_client)
    assert root_bucket.get_all_blobs(recursive=False, relative=True) == ["top.txt"]
    assert sorted(root_bucket.get_all_blobs(recursive=True, relative=True)) == [
        "nested/file.txt",
        "top.txt",
    ]


def test_gcs_bucket_destroy_not_found_raises_web_error(monkeypatch):
    class FailingDeleteBlob(FakeBlob):
        def delete(self):
            raise FakeNotFound("gone")

    b = FailingDeleteBlob("prefix/item.txt")
    client = FakeClient(buckets={"my-bucket": FakeBucket("my-bucket", {b.name: b})})
    monkeypatch.setattr(gcs_util, "_not_found_errors", lambda: (FakeNotFound,))

    bucket = gcs_util.GCSBucket("gs://my-bucket/prefix", client=client)
    with pytest.raises(RambleWebError, match="Could not delete a blob in bucket my-bucket"):
        bucket.destroy(recursive=True)


def test_gcs_blob_single_client_init_and_operations(monkeypatch):
    calls = []
    blob_obj = FakeBlob("dir/file.txt", data=b"content", content_type="text/plain")
    client = FakeClient(buckets={"my-bucket": FakeBucket("my-bucket", {"dir/file.txt": blob_obj})})

    def _counting_client():
        calls.append(1)
        return client

    monkeypatch.setattr(gcs_util, "gcs_client", _counting_client)

    blob = gcs_util.GCSBlob("gs://my-bucket/dir/file.txt")
    assert len(calls) == 1
    assert blob.bucket.client is blob.client
    assert blob.blob_path == "dir/file.txt"
    assert blob.exists()

    blob.upload_to_blob("/tmp/local.txt")
    assert blob_obj.uploaded_from == "/tmp/local.txt"

    headers = blob.get_blob_headers()
    assert headers["Content-type"] == "text/plain"
    assert headers["MD5Hash"] == "abc123"
    assert blob.get_blob_byte_stream().read() == b"content"

    blob.delete_blob()
    assert blob_obj.deleted

    # Empty path handled safely & missing bucket auto-created
    empty_client = FakeClient()
    empty_blob = gcs_util.GCSBlob("gs://new-bucket", client=empty_client)
    assert empty_blob.blob_path == ""
    assert empty_client.created_buckets == ["new-bucket"]


def test_gcs_blob_invalid_scheme_and_missing_get():
    client = FakeClient(buckets={"my-bucket": FakeBucket("my-bucket")})
    with pytest.raises(ValueError, match="Expected a gs:// URL"):
        gcs_util.GCSBlob("http://example.com/a", client=client)

    missing = gcs_util.GCSBlob("gs://my-bucket/does-not-exist", client=client)
    assert not missing.exists()
    with pytest.raises(RambleWebError, match="does not exist"):
        missing.get_blob_byte_stream()
    with pytest.raises(RambleWebError, match="does not exist"):
        missing.get_blob_headers()


def test_gcs_open_variants_and_missing_blob(monkeypatch):
    blob_obj = FakeBlob("path/data.json", data=b'{"ok": true}', content_type="application/json")
    client = FakeClient(
        buckets={"my-bucket": FakeBucket("my-bucket", {"path/data.json": blob_obj})}
    )
    monkeypatch.setattr(gcs_util, "gcs_client", lambda: client)

    for target in (
        "gs://my-bucket/path/data.json",
        urllib.parse.urlparse("gs://my-bucket/path/data.json"),
        urllib.request.Request("gs://my-bucket/path/data.json"),
    ):
        with gcs_util.gcs_open(target) as resp:
            assert resp.geturl() == "gs://my-bucket/path/data.json"
            assert resp.getcode() == 200
            assert resp.headers["Content-type"] == "application/json"
            assert resp.read() == b'{"ok": true}'

    with pytest.raises(RambleWebError, match="GCS blob missing.json does not exist"):
        gcs_util.gcs_open("gs://my-bucket/missing.json")
