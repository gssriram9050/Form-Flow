"""Async Neon S3-compatible Object Storage helpers using boto3."""
import asyncio
from functools import lru_cache
from typing import Optional

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from app.core.config import settings


def is_storage_configured() -> bool:
    return bool(
        settings.S3_ENDPOINT_URL
        and settings.S3_BUCKET
        and settings.S3_ACCESS_KEY_ID
        and settings.S3_SECRET_ACCESS_KEY
    )


@lru_cache(maxsize=4)
def _build_s3_client(
    endpoint_url: str,
    access_key_id: str,
    secret_access_key: str,
    region_name: str,
):
    return boto3.client(
        "s3",
        endpoint_url=endpoint_url,
        aws_access_key_id=access_key_id,
        aws_secret_access_key=secret_access_key,
        region_name=region_name or "auto",
        config=Config(
            signature_version="s3v4",
            s3={"addressing_style": "path"},
        ),
    )


def get_s3_client():
    """Return a cached boto3 S3 client configured with SigV4 and path addressing."""
    if not is_storage_configured():
        return None
    return _build_s3_client(
        settings.S3_ENDPOINT_URL,
        settings.S3_ACCESS_KEY_ID,
        settings.S3_SECRET_ACCESS_KEY,
        settings.S3_REGION,
    )


def _put_sync(key: str, data: bytes, content_type: str) -> None:
    client = get_s3_client()
    if client is None:
        raise RuntimeError("Object storage is not configured.")
    client.put_object(
        Bucket=settings.S3_BUCKET,
        Key=key,
        Body=data,
        ContentType=content_type or "application/octet-stream",
    )


def _get_sync(key: str) -> Optional[bytes]:
    client = get_s3_client()
    if client is None:
        return None
    try:
        resp = client.get_object(Bucket=settings.S3_BUCKET, Key=key)
        body = resp["Body"].read()
        return body
    except ClientError as exc:
        code = str(exc.response.get("Error", {}).get("Code", ""))
        status_code = exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode")
        if code in ("NoSuchKey", "404", "NotFound") or status_code == 404:
            return None
        raise


def _delete_sync(key: str) -> None:
    client = get_s3_client()
    if client is None or not key:
        return
    try:
        client.delete_object(Bucket=settings.S3_BUCKET, Key=key)
    except ClientError:
        pass


async def storage_put_bytes(
    key: str,
    data: bytes,
    content_type: str = "application/octet-stream",
) -> None:
    """Write raw bytes to Neon S3-compatible object storage."""
    await asyncio.to_thread(_put_sync, key, data, content_type)


async def storage_get_bytes(key: str) -> Optional[bytes]:
    """Read raw bytes from Neon S3-compatible object storage."""
    return await asyncio.to_thread(_get_sync, key)


async def storage_delete_key(key: str) -> None:
    """Delete an object key from Neon S3-compatible object storage."""
    if not key:
        return
    await asyncio.to_thread(_delete_sync, key)
