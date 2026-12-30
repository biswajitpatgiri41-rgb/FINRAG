"""Private, replaceable storage backends for original document bytes."""

import asyncio
import hashlib
import os
import re
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol
from uuid import uuid4

from .errors import DocumentStorageError

STORAGE_KEY_PATTERN = re.compile(r"^[0-9a-f]{32}$")
STORAGE_CHUNK_SIZE = 1024 * 1024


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


class LocalDocumentStorage:
    def __init__(self, root: Path) -> None:
        self.root = root.expanduser().resolve()

    def _path_for(self, key: str) -> Path:
        if STORAGE_KEY_PATTERN.fullmatch(key) is None:
            raise DocumentStorageError("Invalid internal storage key")
        return self.root / key

    async def put(self, key: str, chunks: AsyncIterator[bytes]) -> StoredObject:
        destination = self._path_for(key)
        temporary = self.root / f".{key}.{uuid4().hex}.tmp"
        digest = hashlib.sha256()
        byte_size = 0
        try:
            await asyncio.to_thread(self.root.mkdir, parents=True, exist_ok=True)
            if os.name != "nt":
                await asyncio.to_thread(os.chmod, self.root, 0o700)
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
