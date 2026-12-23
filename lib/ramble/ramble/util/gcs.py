# Copyright 2022-2026 The Ramble Authors
#
# Licensed under the Apache License, Version 2.0 <LICENSE-APACHE or
# https://www.apache.org/licenses/LICENSE-2.0> or the MIT license
# <LICENSE-MIT or https://opensource.org/licenses/MIT>, at your
# option. This file may not be copied, modified, or distributed
# except according to those terms.

"""Google Cloud Storage (GCS) utilities for Ramble."""

import os
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional, Tuple, Type, Union

from ramble.util.logger import logger
from ramble.util.web import CloudResponse, RambleWebError


def _not_found_errors() -> Tuple[Type[Exception], ...]:
    try:
        from google.cloud.exceptions import NotFound

        return (NotFound,)
    except ImportError:
        return ()


def _parse_gcs_url(url: Union[str, urllib.parse.ParseResult]) -> urllib.parse.ParseResult:
    parsed = urllib.parse.urlparse(url, allow_fragments=False) if isinstance(url, str) else url
    if parsed.scheme != "gs":
        raise ValueError(f"Expected a gs:// URL, got scheme: {parsed.scheme}")
    return parsed


def gcs_client() -> Any:
    """Create an authenticated GCS client to access GCS buckets and blobs."""
    try:
        import google.auth
        from google.cloud import storage
    except ImportError as ex:
        raise RambleWebError(
            f"google-cloud-storage python module is missing ({ex}). "
            "Please install it to use the gs:// backend."
        ) from ex

    # Disable GCE mTLS for the metadata server to workaround cert errors
    # thrown by google-auth on some GCP VMs. The change on the auth side was introduced in
    # https://github.com/googleapis/google-auth-library-python/pull/1856.
    os.environ.setdefault("GCE_METADATA_MTLS_MODE", "none")

    credentials, project = google.auth.default()
    return storage.Client(project, credentials)


class GCSBucket:
    """Wrapper around a GCS bucket for Ramble operations."""

    def __init__(
        self,
        url: Union[str, urllib.parse.ParseResult],
        client: Optional[Any] = None,
    ) -> None:
        parsed = _parse_gcs_url(url)
        self.url: urllib.parse.ParseResult = parsed
        self.name: str = parsed.netloc
        self.prefix: str = parsed.path.lstrip("/")
        self.client: Any = client or gcs_client()
        self.bucket: Optional[Any] = None

        logger.debug(f"New GCS bucket: name={self.name}, prefix={self.prefix}")

    def exists(self) -> bool:
        if not self.bucket:
            not_found = _not_found_errors()
            try:
                self.bucket = self.client.bucket(self.name)
            except not_found as ex:
                raise RambleWebError(f"Failed check for bucket {self.name}: {ex}") from ex
        return self.bucket is not None

    def create(self) -> None:
        if not self.bucket:
            self.bucket = self.client.create_bucket(self.name)

    def get_blob(self, blob_path: str) -> Any:
        if self.exists():
            assert self.bucket is not None
            return self.bucket.get_blob(blob_path)
        return None

    def blob(self, blob_path: str) -> Any:
        if self.exists():
            assert self.bucket is not None
            return self.bucket.blob(blob_path)
        return None

    def get_all_blobs(self, recursive: bool = True, relative: bool = True) -> List[str]:
        """Return a list of blob paths within this bucket under ``self.prefix``."""
        logger.debug(f"Getting GCS blobs... Recurse {recursive} -- Rel: {relative}")
        if not self.exists():
            return []

        assert self.bucket is not None
        all_blobs = self.bucket.list_blobs(prefix=self.prefix)
        prefix_parts = [p for p in self.prefix.split("/") if p]
        base_dirs = len(prefix_parts) + 1

        blob_list: List[str] = []
        for blob in all_blobs:
            if not recursive and len(blob.name.split("/")) > base_dirs:
                continue
            name = (
                os.path.relpath(blob.name, self.prefix) if relative and self.prefix else blob.name
            )
            blob_list.append(name)

        return blob_list

    def destroy(self, recursive: bool = False, **kwargs: Any) -> None:
        """Delete blobs under ``self.prefix`` using GCS batch operations."""
        logger.debug(f"Bucket.destroy(recursive={recursive})")
        not_found = _not_found_errors()
        try:
            bucket_blobs = self.get_all_blobs(recursive=recursive, relative=False)
            batch_size = 1000
            for i in range(0, len(bucket_blobs), batch_size):
                with self.client.batch():
                    for blob_name in bucket_blobs[i : i + batch_size]:
                        blob = self.blob(blob_name)
                        if blob is not None:
                            blob.delete()
        except not_found as ex:
            raise RambleWebError(f"Could not delete a blob in bucket {self.name}: {ex}") from ex


class GCSBlob:
    """Wrapper around a GCS blob for Ramble operations."""

    def __init__(
        self,
        url: Union[str, urllib.parse.ParseResult],
        client: Optional[Any] = None,
    ) -> None:
        parsed = _parse_gcs_url(url)
        self.url: urllib.parse.ParseResult = parsed
        self.client: Any = client or gcs_client()
        self.bucket: GCSBucket = GCSBucket(parsed, client=self.client)
        self.blob_path: str = parsed.path.lstrip("/")

        logger.debug(f"New GCSBlob: blob_path={self.blob_path}")

        if not self.bucket.exists():
            logger.warn(f"The bucket {self.bucket.name} does not exist, it will be created")
            self.bucket.create()

    def get(self) -> Any:
        return self.bucket.get_blob(self.blob_path)

    def exists(self) -> bool:
        not_found = _not_found_errors()
        try:
            blob = self.bucket.blob(self.blob_path)
            return bool(blob.exists()) if blob is not None else False
        except not_found:
            return False

    def delete_blob(self) -> None:
        not_found = _not_found_errors()
        try:
            blob = self.bucket.blob(self.blob_path)
            if blob is not None:
                blob.delete()
        except not_found as ex:
            logger.error(f"{ex}, Could not delete gcs blob {self.blob_path}")

    def upload_to_blob(self, local_file_path: str) -> None:
        blob = self.bucket.blob(self.blob_path)
        if blob is None:
            raise RambleWebError(f"Unable to access GCS blob {self.blob_path}")
        blob.upload_from_filename(local_file_path)

    def get_blob_byte_stream(self) -> Any:
        blob = self.get()
        if blob is None:
            raise RambleWebError(f"GCS blob {self.blob_path} does not exist")
        return blob.open(mode="rb")

    def get_blob_headers(self) -> Dict[str, Any]:
        blob = self.get()
        if blob is None:
            raise RambleWebError(f"GCS blob {self.blob_path} does not exist")
        return {
            "Content-type": blob.content_type,
            "Content-encoding": blob.content_encoding,
            "Content-language": blob.content_language,
            "MD5Hash": blob.md5_hash,
        }


def gcs_open(
    url_or_req: Union[str, urllib.parse.ParseResult, urllib.request.Request],
) -> CloudResponse:
    """Open a reader stream to a blob object on GCS."""
    raw_url: Union[str, urllib.parse.ParseResult]
    if hasattr(url_or_req, "get_full_url"):
        raw_url = url_or_req.get_full_url()  # type: ignore[union-attr]
    else:
        raw_url = url_or_req  # type: ignore[assignment]

    parsed = _parse_gcs_url(raw_url)
    gcsblob = GCSBlob(parsed)

    if not gcsblob.exists():
        raise RambleWebError(f"GCS blob {gcsblob.blob_path} does not exist")

    stream = gcsblob.get_blob_byte_stream()
    headers = gcsblob.get_blob_headers()
    return CloudResponse(stream, headers, parsed.geturl())
