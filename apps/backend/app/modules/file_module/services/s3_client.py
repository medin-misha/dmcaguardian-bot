from pathlib import Path
from typing import AsyncGenerator, BinaryIO
from urllib.parse import urlparse
from uuid import uuid4

import aiobotocore.session
from botocore.config import Config

from app.core.config import settings


class S3Client:
    """Async S3 client for upload, download, and delete operations."""

    @property
    def _scheme(self) -> str:
        return "https" if settings.s3_secure else "http"

    def _client(self):
        return aiobotocore.session.get_session().create_client(
            "s3",
            config=Config(
                connect_timeout=3, read_timeout=8, retries={"total_max_attempts": 2},
                s3={"addressing_style": "path"},
                request_checksum_calculation="when_required",
                response_checksum_validation="when_required",
            ),
            endpoint_url=f"{self._scheme}://{settings.s3_endpoint}",
            aws_access_key_id=settings.s3_access_key,
            aws_secret_access_key=settings.s3_secret_key,
        )

    def _key_from_link(self, link: str) -> str:
        """Extract the object key from a full bucket URL, path, or raw key."""
        parsed = urlparse(link)
        if parsed.query or parsed.fragment or parsed.params or "\\" in link or "%" in link:
            raise ValueError("Invalid stored object reference")
        if parsed.scheme or link.startswith("/"):
            if parsed.scheme and (parsed.scheme not in {"http", "https"} or parsed.netloc not in {settings.s3_endpoint, "minio:9000", "seaweedfs:8333"}):
                raise ValueError("Unknown storage origin")
            prefix = f"/{settings.s3_bucket}/"
            if not parsed.path.startswith(prefix):
                raise ValueError("Unexpected storage bucket")
            key = parsed.path[len(prefix):]
        else:
            key = link.removeprefix(f"{settings.s3_bucket}/")
            if key == link and "/" in key:
                raise ValueError("Ambiguous raw key")
        if any(part in {"", ".", ".."} for part in key.split("/")):
            raise ValueError("Empty or ambiguous object key")
        return key

    async def create(self, file_obj: BinaryIO, filename: str, content_type: str) -> str:
        """Upload file to bucket. Returns internal link stored in DB.

        Streams directly from the file-like object — no extra bytes copy in memory.
        ContentLength is required by S3; determined via seek without reading the data.
        """
        ext = Path(filename).suffix
        if not ext[1:].isalnum() or len(ext) > 16:
            ext = ""
        key = f"{uuid4().hex}{ext}"

        file_obj.seek(0, 2)
        size = file_obj.tell()
        file_obj.seek(0)

        async with self._client() as client:
            await client.put_object(
                Bucket=settings.s3_bucket,
                Key=key,
                Body=file_obj,
                ContentLength=size,
                ContentType=content_type,
            )

        return (
            f"{self._scheme}://{settings.s3_endpoint}/{settings.s3_bucket}/{key}"
        )

    async def read(self, link: str) -> bytes:
        """Download file from bucket by its stored link. Returns raw bytes."""
        key = self._key_from_link(link)

        async with self._client() as client:
            response = await client.get_object(
                Bucket=settings.s3_bucket,
                Key=key,
            )
            async with response["Body"] as stream:
                return await stream.read()

    async def stream(
        self, link: str, chunk_size: int = 1024 * 1024
    ) -> AsyncGenerator[bytes, None]:
        """Asynchronously stream chunks of a file from S3."""
        key = self._key_from_link(link)

        async with self._client() as client:
            response = await client.get_object(
                Bucket=settings.s3_bucket,
                Key=key,
            )
            body = response["Body"]
            async with body:
                while chunk := await body.read(chunk_size):
                    yield chunk

    async def delete(self, link: str) -> None:
        """Delete file from bucket by its stored link."""
        key = self._key_from_link(link)

        async with self._client() as client:
            await client.delete_object(
                Bucket=settings.s3_bucket,
                Key=key,
            )


s3_client = S3Client()
