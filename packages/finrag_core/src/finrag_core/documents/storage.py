"""Private, replaceable storage backends for original document bytes."""

import asyncio
import hashlib
import os
import re
import tempfile
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, Protocol, cast
from uuid import UUID, uuid4

import boto3  # type: ignore[import-untyped]
from botocore.config import Config as BotoConfig  # type: ignore[import-untyped]
from botocore.exceptions import BotoCoreError, ClientError  # type: ignore[import-untyped]
from pydantic import SecretStr

from .errors import DocumentStorageError

STORAGE_KEY_PATTERN = re.compile(
    r"^(?:[0-9a-f]{32}|workspaces/[0-9a-f]{32}/"
    r"(?:documents/[0-9a-f]{32}|reports/[0-9a-f]{32}/[1-9][0-9]{0,5}/"
    r"[0-9a-f]{32}\.(?:pdf|docx|xlsx)))$"
)
STORAGE_CHUNK_SIZE = 1024 * 1024


def make_workspace_storage_key(workspace_id: UUID, object_id: UUID) -> str:
    return f"workspaces/{workspace_id.hex}/documents/{object_id.hex}"


def make_workspace_report_storage_key(
    workspace_id: UUID,
    report_id: UUID,
    report_format: str,
    attempt_count: int,
) -> str:
    if report_format not in {"pdf", "docx", "xlsx"}:
        raise ValueError("Unsupported report export format")
    if not 1 <= attempt_count <= 999999:
        raise ValueError("Invalid report attempt number")
    return (
        f"workspaces/{workspace_id.hex}/reports/{report_id.hex}/"
        f"{attempt_count}/{report_id.hex}.{report_format}"
    )


@dataclass(frozen=True)
class StoredObject:
    byte_size: int
    checksum_sha256: str


class DocumentStorage(Protocol):
    async def put(self, key: str, chunks: AsyncIterator[bytes]) -> StoredObject:
        """Store a generated object key and return verified bytes metadata."""

    def read_chunks(self, key: str) -> AsyncIterator[bytes]:
        """Read a private object as bounded chunks."""

    async def delete(self, key: str) -> None:
        """Delete a private object. Missing keys are treated as already deleted."""

    async def check_connection(self) -> None:
        """Verify that the storage backend is available."""

    async def aclose(self) -> None:
        """Release backend resources."""


class _R2Body(Protocol):
    def read(self, amount: int) -> bytes: ...

    def close(self) -> None: ...


class _R2Client(Protocol):
    def head_bucket(self, *, Bucket: str) -> object: ...

    def head_object(self, *, Bucket: str, Key: str) -> Mapping[str, object]: ...

    def upload_fileobj(
        self,
        Fileobj: BinaryIO,
        Bucket: str,
        Key: str,
        *,
        ExtraArgs: dict[str, dict[str, str]],
    ) -> None: ...

    def get_object(self, *, Bucket: str, Key: str) -> Mapping[str, _R2Body]: ...

    def delete_object(self, *, Bucket: str, Key: str) -> object: ...

    def close(self) -> None: ...


class LocalDocumentStorage:
    def __init__(self, root: Path) -> None:
        self.root = root.expanduser().resolve()

    def _path_for(self, key: str) -> Path:
        if STORAGE_KEY_PATTERN.fullmatch(key) is None:
            raise DocumentStorageError("Invalid internal storage key")
        return self.root.joinpath(*key.split("/"))

    async def check_connection(self) -> None:
        try:
            await asyncio.to_thread(self.root.mkdir, parents=True, exist_ok=True)
            await asyncio.to_thread(self._check_writable)
        except OSError as exc:
            raise DocumentStorageError("Could not access document storage") from exc

    def _check_writable(self) -> None:
        with tempfile.TemporaryFile(dir=self.root):
            pass

    async def aclose(self) -> None:
        return None

    async def put(self, key: str, chunks: AsyncIterator[bytes]) -> StoredObject:
        destination = self._path_for(key)
        temporary = destination.parent / f".{destination.name}.{uuid4().hex}.tmp"
        digest = hashlib.sha256()
        byte_size = 0
        try:
            await asyncio.to_thread(destination.parent.mkdir, parents=True, exist_ok=True)
            if os.name != "nt":
                await asyncio.to_thread(os.chmod, destination.parent, 0o700)
            descriptor = await asyncio.to_thread(
                os.open,
                temporary,
                os.O_CREAT | os.O_EXCL | os.O_WRONLY,
                0o600,
            )
            with os.fdopen(descriptor, "wb") as target:
                async for chunk in chunks:
                    if not isinstance(chunk, bytes):
                        raise DocumentStorageError("Storage stream must yield bytes")
                    if not chunk:
                        continue
                    await asyncio.to_thread(target.write, chunk)
                    digest.update(chunk)
                    byte_size += len(chunk)
                await asyncio.to_thread(target.flush)
                await asyncio.to_thread(os.fsync, target.fileno())
            await asyncio.to_thread(os.replace, temporary, destination)
        except OSError as exc:
            raise DocumentStorageError("Could not store document bytes") from exc
        finally:
            await asyncio.to_thread(temporary.unlink, missing_ok=True)
        return StoredObject(byte_size=byte_size, checksum_sha256=digest.hexdigest())

    async def read_chunks(self, key: str) -> AsyncIterator[bytes]:
        path = self._path_for(key)
        try:
            source = await asyncio.to_thread(path.open, "rb")
        except OSError as exc:
            raise DocumentStorageError("Could not read stored document bytes") from exc
        try:
            while chunk := await asyncio.to_thread(source.read, STORAGE_CHUNK_SIZE):
                yield chunk
        except OSError as exc:
            raise DocumentStorageError("Could not read stored document bytes") from exc
        finally:
            await asyncio.to_thread(source.close)

    async def delete(self, key: str) -> None:
        path = self._path_for(key)
        try:
            await asyncio.to_thread(path.unlink, missing_ok=True)
        except OSError as exc:
            raise DocumentStorageError("Could not delete stored document bytes") from exc


class R2DocumentStorage:
    """Private Cloudflare R2 storage through its S3-compatible API."""

    def __init__(
        self,
        *,
        account_id: str,
        bucket_name: str,
        access_key_id: SecretStr,
        secret_access_key: SecretStr,
        client: _R2Client | None = None,
    ) -> None:
        if not re.fullmatch(r"[a-zA-Z0-9-]{1,64}", account_id):
            raise ValueError("R2_ACCOUNT_ID is invalid")
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,61}[a-z0-9]", bucket_name):
            raise ValueError("R2_BUCKET_NAME is invalid")
        if not access_key_id.get_secret_value().strip():
            raise ValueError("R2_ACCESS_KEY_ID must not be empty")
        if not secret_access_key.get_secret_value().strip():
            raise ValueError("R2_SECRET_ACCESS_KEY must not be empty")
        self._bucket_name = bucket_name
        self._owns_client = client is None
        self._client = client or cast(
            _R2Client,
            boto3.client(
                "s3",
                endpoint_url=f"https://{account_id}.r2.cloudflarestorage.com",
                region_name="auto",
                aws_access_key_id=access_key_id.get_secret_value(),
                aws_secret_access_key=secret_access_key.get_secret_value(),
                config=BotoConfig(
                    connect_timeout=10,
                    read_timeout=60,
                    retries={"max_attempts": 3, "mode": "standard"},
                ),
            ),
        )

    async def check_connection(self) -> None:
        try:
            await asyncio.to_thread(self._client.head_bucket, Bucket=self._bucket_name)
        except (BotoCoreError, ClientError, OSError) as exc:
            raise DocumentStorageError("Could not connect to document storage") from exc

    async def aclose(self) -> None:
        if self._owns_client:
            await asyncio.to_thread(self._client.close)

    async def put(self, key: str, chunks: AsyncIterator[bytes]) -> StoredObject:
        _validate_storage_key(key)
        digest = hashlib.sha256()
        byte_size = 0
        object_uploaded = False
        try:
            with cast(BinaryIO, tempfile.TemporaryFile(mode="w+b")) as source:
                async for chunk in chunks:
                    if not isinstance(chunk, bytes):
                        raise DocumentStorageError("Storage stream must yield bytes")
                    if not chunk:
                        continue
                    await asyncio.to_thread(source.write, chunk)
                    digest.update(chunk)
                    byte_size += len(chunk)
                checksum = digest.hexdigest()
                await asyncio.to_thread(source.flush)
                await asyncio.to_thread(source.seek, 0)
                upload_task = asyncio.create_task(
                    asyncio.to_thread(
                        self._client.upload_fileobj,
                        source,
                        self._bucket_name,
                        key,
                        ExtraArgs={"Metadata": {"sha256": checksum}},
                    )
                )
                try:
                    await asyncio.shield(upload_task)
                except asyncio.CancelledError:
                    try:
                        await upload_task
                    except (BotoCoreError, ClientError, OSError) as upload_error:
                        raise DocumentStorageError(
                            "Could not store document bytes"
                        ) from upload_error
                    object_uploaded = True
                    raise
                object_uploaded = True
                metadata = await asyncio.to_thread(
                    self._client.head_object,
                    Bucket=self._bucket_name,
                    Key=key,
                )
                object_metadata = metadata.get("Metadata")
                if (
                    metadata.get("ContentLength") != byte_size
                    or not isinstance(object_metadata, Mapping)
                    or object_metadata.get("sha256") != checksum
                ):
                    raise DocumentStorageError("R2 checksum verification failed")
        except asyncio.CancelledError:
            if object_uploaded:
                await self.delete(key)
            raise
        except (DocumentStorageError, BotoCoreError, ClientError, OSError) as exc:
            if object_uploaded:
                try:
                    await self.delete(key)
                except DocumentStorageError as cleanup_error:
                    raise DocumentStorageError(
                        "R2 upload validation failed and temporary object cleanup failed"
                    ) from cleanup_error
            if isinstance(exc, DocumentStorageError):
                raise
            raise DocumentStorageError("Could not store document bytes") from exc
        return StoredObject(byte_size=byte_size, checksum_sha256=checksum)

    async def read_chunks(self, key: str) -> AsyncIterator[bytes]:
        _validate_storage_key(key)
        body: _R2Body | None = None
        try:
            result = await asyncio.to_thread(
                self._client.get_object,
                Bucket=self._bucket_name,
                Key=key,
            )
            body = result["Body"]
            while chunk := await asyncio.to_thread(body.read, STORAGE_CHUNK_SIZE):
                yield chunk
        except (BotoCoreError, ClientError, OSError, KeyError, TypeError) as exc:
            raise DocumentStorageError("Could not read stored document bytes") from exc
        finally:
            if body is not None:
                await asyncio.to_thread(body.close)

    async def delete(self, key: str) -> None:
        _validate_storage_key(key)
        try:
            await asyncio.to_thread(
                self._client.delete_object,
                Bucket=self._bucket_name,
                Key=key,
            )
        except (BotoCoreError, ClientError, OSError) as exc:
            raise DocumentStorageError("Could not delete stored document bytes") from exc


def _validate_storage_key(key: str) -> None:
    if STORAGE_KEY_PATTERN.fullmatch(key) is None:
        raise DocumentStorageError("Invalid internal storage key")


def create_document_storage(
    *,
    backend: str,
    local_root: Path,
    r2_account_id: str | None = None,
    r2_bucket_name: str | None = None,
    r2_access_key_id: SecretStr | None = None,
    r2_secret_access_key: SecretStr | None = None,
) -> DocumentStorage:
    if backend == "local":
        return LocalDocumentStorage(local_root)
    if backend == "r2":
        if (
            r2_account_id is None
            or r2_bucket_name is None
            or r2_access_key_id is None
            or r2_secret_access_key is None
        ):
            raise ValueError("R2 storage requires account, bucket, access key, and secret key")
        return R2DocumentStorage(
            account_id=r2_account_id,
            bucket_name=r2_bucket_name,
            access_key_id=r2_access_key_id,
            secret_access_key=r2_secret_access_key,
        )
    raise ValueError("FINRAG_DOCUMENT_STORAGE_BACKEND must be 'local' or 'r2'")
