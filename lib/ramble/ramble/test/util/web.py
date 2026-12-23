# Copyright 2022-2026 The Ramble Authors
#
# Licensed under the Apache License, Version 2.0 <LICENSE-APACHE or
# https://www.apache.org/licenses/LICENSE-2.0> or the MIT license
# <LICENSE-MIT or https://opensource.org/licenses/MIT>, at your
# option. This file may not be copied, modified, or distributed
# except according to those terms.
"""Perform tests of the util/web functions"""

import pytest

import ramble.util.url as url_util
import ramble.util.web as web_util


def test_get_header():
    headers = {"Content-type": "text/plain"}

    assert web_util.get_header(headers, "Content-type") == "text/plain"

    # test fuzzy lookup
    assert web_util.get_header(headers, "contentType") == "text/plain"
    headers["contentType"] = "text/html"
    assert web_util.get_header(headers, "contentType") == "text/html"

    # test no match
    with pytest.raises(KeyError):
        web_util.get_header(headers, "ContentLength")


def test_gcs_url_exists(monkeypatch):

    def _get_client():
        return MockGcsClient()

    import ramble.util.gcs

    monkeypatch.setattr(ramble.util.gcs, "gcs_client", _get_client)
    test_url = "gs://abc/xyz.txt"
    with pytest.raises(MockGcsClientError, match="Mock error for bucket abc"):
        web_util.url_exists(test_url)


class MockGcsClient:
    def bucket(self, name):
        raise MockGcsClientError(f"Mock error for bucket {name}")


class MockGcsClientError(Exception):
    pass


def test_uses_ssl(monkeypatch):
    # Test https
    url = url_util.parse("https://example.com")
    assert web_util.uses_ssl(url)

    # Test http
    url = url_util.parse("http://example.com")
    assert not web_util.uses_ssl(url)

    # Test s3 without S3_ENDPOINT_URL
    url = url_util.parse("s3://my-bucket/key")
    assert web_util.uses_ssl(url)

    # Test s3 with http S3_ENDPOINT_URL
    monkeypatch.setenv("S3_ENDPOINT_URL", "http://s3.local")
    url = url_util.parse("s3://my-bucket/key")
    assert not web_util.uses_ssl(url)

    # Test s3 with https S3_ENDPOINT_URL
    monkeypatch.setenv("S3_ENDPOINT_URL", "https://s3.local")
    url = url_util.parse("s3://my-bucket/key")
    assert web_util.uses_ssl(url)
    monkeypatch.delenv("S3_ENDPOINT_URL")

    # Test gs
    url = url_util.parse("gs://my-bucket/key")
    assert web_util.uses_ssl(url)

    # Test file
    url = url_util.parse("file:///path/to/file")
    assert not web_util.uses_ssl(url)


def test_url_exists_file(tmpdir):
    # Test existing file
    p = tmpdir.join("exists.txt")
    p.write("content")
    assert web_util.url_exists(f"file://{str(p)}")

    # Test non-existing file
    assert not web_util.url_exists(f"file://{str(p)}/nonexistent.txt")


def test_push_to_url_file(tmpdir):
    local_file = tmpdir.join("local.txt")
    local_file.write("some data")
    remote_dir = tmpdir.mkdir("remote")
    remote_file_path = remote_dir.join("remote.txt")

    # Test copy
    web_util.push_to_url(str(local_file), f"file://{str(remote_file_path)}", keep_original=True)
    assert local_file.exists()
    assert remote_file_path.exists()
    assert remote_file_path.read() == "some data"
    remote_file_path.remove()

    # Test move
    web_util.push_to_url(str(local_file), f"file://{str(remote_file_path)}", keep_original=False)
    assert not local_file.exists()
    assert remote_file_path.exists()
    assert remote_file_path.read() == "some data"


def test_remove_url_file(tmpdir):
    # Test remove file
    p = tmpdir.join("file.txt")
    p.write("content")
    web_util.remove_url(f"file://{str(p)}")
    assert not p.exists()

    # Test remove directory recursively
    d = tmpdir.mkdir("dir")
    f = d.join("file.txt")
    f.write("content")
    web_util.remove_url(f"file://{str(d)}", recursive=True)
    assert not d.exists()


def test_push_dir_to_url_file(tmpdir):
    local_dir = tmpdir.mkdir("src_dir")
    f1 = local_dir.join("file1.txt")
    f1.write("data1")
    sub_dir = local_dir.mkdir("subdir")
    f2 = sub_dir.join("file2.txt")
    f2.write("data2")

    remote_dir = tmpdir.mkdir("dest_dir")
    dest_url = f"file://{str(remote_dir)}"

    web_util.push_dir_to_url(str(local_dir), dest_url)

    assert remote_dir.join("file1.txt").exists()
    assert remote_dir.join("file1.txt").read() == "data1"
    assert remote_dir.join("subdir").join("file2.txt").exists()
    assert remote_dir.join("subdir").join("file2.txt").read() == "data2"


def test_push_dir_to_url_gcs(monkeypatch, tmpdir):
    local_dir = tmpdir.mkdir("src_gcs_dir")
    f1 = local_dir.join("file1.txt")
    f1.write("data1")

    uploaded_args = {}

    class MockGCSBucket:
        def __init__(self, url):
            self.bucket = "mock_bucket_obj"

        def exists(self):
            return True

        def create(self):
            pass

    def mock_upload_many(bucket, filenames, source_directory, blob_name_prefix, **kwargs):
        uploaded_args["bucket"] = bucket
        uploaded_args["filenames"] = filenames
        uploaded_args["source_directory"] = source_directory
        uploaded_args["blob_name_prefix"] = blob_name_prefix
        uploaded_args.update(kwargs)

    import google.cloud.storage.transfer_manager as tm

    import ramble.util.gcs as gcs_util

    monkeypatch.setattr(gcs_util, "GCSBucket", MockGCSBucket)
    monkeypatch.setattr(tm, "upload_many_from_filenames", mock_upload_many)

    web_util.push_dir_to_url(str(local_dir), "gs://mock-bucket/prefix/path")

    assert uploaded_args["bucket"] == "mock_bucket_obj"
    assert "file1.txt" in uploaded_args["filenames"]
    assert uploaded_args["source_directory"] == str(local_dir)
    assert uploaded_args["blob_name_prefix"] == "prefix/path/"


def test_check_push_scheme():
    url_file = web_util.check_push_scheme("file:///path/to/file")
    assert url_file.scheme == "file"

    url_s3 = web_util.check_push_scheme("s3://bucket/key")
    assert url_s3.scheme == "s3"

    url_gs = web_util.check_push_scheme("gs://bucket/key")
    assert url_gs.scheme == "gs"

    with pytest.raises(NotImplementedError, match="Unrecognized URL scheme: http"):
        web_util.check_push_scheme("http://example.com/file")

    with pytest.raises(NotImplementedError, match="Unrecognized URL scheme: ftp"):
        web_util.check_push_scheme("ftp://example.com/file")


def test_push_dir_to_url_unsupported_scheme(tmpdir):
    local_dir = tmpdir.mkdir("src_dir")
    f1 = local_dir.join("file1.txt")
    f1.write("content")

    with pytest.raises(NotImplementedError, match="Unrecognized URL scheme: http"):
        web_util.push_dir_to_url(str(local_dir), "http://example.com/remote_dir")


def test_read_from_url_and_url_exists_web_error(monkeypatch):
    def _mock_urlopen(*args, **kwargs):
        raise web_util.URLError("mock connection error")

    monkeypatch.setattr(web_util, "_urlopen", _mock_urlopen)

    with pytest.raises(web_util.RambleWebError, match="Download failed"):
        web_util.read_from_url("http://example.com/nonexistent")

    with pytest.raises(web_util.RambleWebError, match="Download failed"):
        web_util.read_from_url("http://example.com/nonexistent", accept_content_type="text/html")

    assert not web_util.url_exists("http://example.com/nonexistent")


def test_gcs_open_missing_blob_raises_ramble_web_error(monkeypatch):
    import ramble.util.gcs

    class DummyGCSBlob:
        def __init__(self, url):
            self.blob_path = "missing/blob.tar.gz"

        def exists(self):
            return False

    monkeypatch.setattr(ramble.util.gcs, "GCSBlob", DummyGCSBlob)

    with pytest.raises(web_util.RambleWebError, match="Download failed"):
        web_util.read_from_url("gs://my-bucket/missing/blob.tar.gz")

    assert not web_util.url_exists("gs://my-bucket/missing/blob.tar.gz")


def test_cloud_response_stream_interface():
    import io

    stream = io.BytesIO(b"line1\nline2\n")
    headers = {"Content-type": "text/plain"}
    resp = web_util.CloudResponse(stream, headers, "gs://bucket/file.txt", code=200)

    assert resp.geturl() == "gs://bucket/file.txt"
    assert resp.getcode() == 200
    assert resp.headers == headers
    assert resp.read(5) == b"line1"
    assert resp.read(-1) == b"\nline2\n"

    stream2 = io.BytesIO(b"a\nb\n")
    with web_util.CloudResponse(stream2, headers, "s3://bucket/file.txt") as resp2:
        assert list(resp2) == [b"a\n", b"b\n"]
    assert stream2.closed


def test_read_from_url_s3_and_content_type_filter(monkeypatch):
    import io

    import ramble.util.s3 as s3_util

    stream = io.BytesIO(b"payload")
    headers = {"content-type": "application/octet-stream"}

    def _fake_s3_open(url):
        return web_util.CloudResponse(stream, headers, url.geturl(), code=200)

    monkeypatch.setattr(s3_util, "s3_open", _fake_s3_open)

    url, resp_headers, resp = web_util.read_from_url("s3://my-bucket/data.bin")
    assert url == "s3://my-bucket/data.bin"
    assert resp_headers == headers
    with resp:
        assert resp.read() == b"payload"

    # Reject non-matching content type and close stream
    stream2 = io.BytesIO(b"payload")
    monkeypatch.setattr(
        s3_util,
        "s3_open",
        lambda url: web_util.CloudResponse(stream2, headers, url.geturl(), code=200),
    )
    assert web_util.read_from_url("s3://my-bucket/data.bin", accept_content_type="text/html") == (
        None,
        None,
        None,
    )
    assert stream2.closed


def test_s3_push_exists_and_remove_url(monkeypatch, tmpdir):
    import io

    import ramble.util.s3 as s3_util

    class FakeClientError(Exception):
        def __init__(self, code):
            super().__init__(code)
            self.response = {"Error": {"Code": code}}

    class FakeS3Client:
        ClientError = FakeClientError

        def __init__(self):
            self.uploaded = []
            self.deleted = []
            self.objects = {"dir/existing.txt": b"hi"}

        def upload_file(self, local_path, bucket, key, ExtraArgs=None):
            self.uploaded.append((local_path, bucket, key, ExtraArgs))

        def get_object(self, Bucket, Key):
            if Key not in self.objects:
                raise FakeClientError("NoSuchKey")
            return {"Body": io.BytesIO(self.objects[Key])}

        def delete_object(self, Bucket, Key):
            self.deleted.append((Bucket, Key))

    client = FakeS3Client()
    monkeypatch.setattr(s3_util, "create_s3_session", lambda url, connection=None: client)
    monkeypatch.setattr(s3_util, "get_mirror_connection", lambda url, url_type="push": {})

    local_file = tmpdir.join("upload.txt")
    local_file.write("hello")
    web_util.push_to_url(str(local_file), "s3://my-bucket/dir/upload.txt", keep_original=True)
    assert local_file.exists()
    assert client.uploaded == [(str(local_file), "my-bucket", "dir/upload.txt", {})]

    assert web_util.url_exists("s3://my-bucket/dir/existing.txt")
    assert not web_util.url_exists("s3://my-bucket/dir/missing.txt")

    web_util.remove_url("s3://my-bucket/dir/existing.txt")
    assert client.deleted == [("my-bucket", "dir/existing.txt")]
