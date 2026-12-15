"""File storage for uploads: a local folder in development, S3 in production."""

from __future__ import annotations

import asyncio
import uuid
from pathlib import Path
from typing import Protocol

from app.config import get_settings


class Storage(Protocol):
    async def put(self, key: str, data: bytes, content_type: str) -> str:
        """Store the bytes and return the public URL."""


class LocalStorage:
    def __init__(self, root: Path, base_url: str) -> None:
        self.root = root
        self.base_url = base_url.rstrip("/")

    async def put(self, key: str, data: bytes, content_type: str) -> str:
        path = self.root / key
        path.parent.mkdir(parents=True, exist_ok=True)
        await asyncio.to_thread(path.write_bytes, data)
        return f"{self.base_url}/{key}"


class S3Storage:
    def __init__(self, bucket: str, base_url: str, region: str) -> None:
        import boto3  # imported here so development does not need it

        self.bucket = bucket
        self.base_url = base_url.rstrip("/")
        self.client = boto3.client("s3", region_name=region)

    async def put(self, key: str, data: bytes, content_type: str) -> str:
        await asyncio.to_thread(
            self.client.put_object,
            Bucket=self.bucket,
            Key=key,
            Body=data,
            ContentType=content_type,
            CacheControl="public, max-age=31536000, immutable",
        )
        return f"{self.base_url}/{key}"


def get_storage() -> Storage:
    s = get_settings()
    if s.s3_bucket:
        return S3Storage(s.s3_bucket, s.media_base_url, s.s3_region)
    return LocalStorage(Path(s.media_dir), s.media_base_url)


def new_key(outlet_id: uuid.UUID, ext: str) -> str:
    return f"{outlet_id}/{uuid.uuid4().hex}.{ext}"
