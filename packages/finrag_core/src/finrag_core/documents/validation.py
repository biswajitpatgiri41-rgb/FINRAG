"""Content-based validation for supported document uploads."""

import codecs
import csv
import hashlib
import io
import unicodedata
import zipfile
from dataclasses import dataclass
from enum import StrEnum
from pathlib import PurePosixPath
from typing import BinaryIO

from .errors import (
    DocumentTooLargeError,
    InvalidDocumentUploadError,
    UnsupportedDocumentTypeError,
)

UPLOAD_READ_SIZE = 1024 * 1024
MAX_FILENAME_LENGTH = 255
MAX_ZIP_ENTRIES = 10_000
MAX_ZIP_UNCOMPRESSED_BYTES = 1024 * 1024 * 1024
TEXT_MIME_TYPES = {
    ".csv": {"text/csv", "application/csv", "application/vnd.ms-excel"},
    ".txt": {"text/plain"},
    ".md": {"text/markdown", "text/plain"},
    ".markdown": {"text/markdown", "text/plain"},
}
OOXML_MIME_TYPES = {
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}


class DocumentFormat(StrEnum):
    PDF = "pdf"
    CSV = "csv"
    XLSX = "xlsx"
    DOCX = "docx"
    TXT = "txt"
    MARKDOWN = "markdown"


@dataclass(frozen=True)
class ValidatedDocumentFile:
    filename: str
    format: DocumentFormat
    media_type: str
    byte_size: int
    checksum_sha256: str


def _safe_filename(filename: str) -> str:
    normalized = unicodedata.normalize("NFC", filename.replace("\\", "/").rsplit("/", 1)[-1])
    normalized = normalized.strip()
    if (
        not normalized
        or len(normalized) > MAX_FILENAME_LENGTH
        or normalized in {".", ".."}
        or normalized.startswith(".")
        or any(unicodedata.category(character) == "Cc" for character in normalized)
    ):
        raise InvalidDocumentUploadError("The uploaded filename is invalid")
    return normalized


def _matches_csv_structure(sample_text: str) -> bool:
    lines = [line for line in sample_text.splitlines()[:50] if line.strip()]
    if not lines:
        return False
    sample = "\n".join(lines)
    for delimiter in (",", ";", "\t", "|"):
        try:
            rows = list(csv.reader(io.StringIO(sample), delimiter=delimiter, strict=True))
        except csv.Error:
            continue
        widths = {len(row) for row in rows if row}
        if len(widths) == 1 and widths and next(iter(widths)) > 1:
            return True
    return False


def _validate_ooxml_package(source: BinaryIO, extension: str, max_file_size: int) -> None:
    try:
        source.seek(0)
        if not zipfile.is_zipfile(source):
            raise InvalidDocumentUploadError("The document signature is invalid")
        source.seek(0)
        with zipfile.ZipFile(source) as archive:
            entries = archive.infolist()
            if len(entries) > MAX_ZIP_ENTRIES:
                raise InvalidDocumentUploadError("The office document contains too many entries")
            if sum(entry.file_size for entry in entries) > min(
                MAX_ZIP_UNCOMPRESSED_BYTES, max_file_size * 100
            ):
                raise InvalidDocumentUploadError("The office document expands beyond the limit")
            names: set[str] = set()
            for entry in entries:
                name = entry.filename
                archive_path = PurePosixPath(name)
                if (
                    not name
                    or "\\" in name
                    or name.startswith("/")
                    or ".." in archive_path.parts
                    or entry.flag_bits & 0x1
                ):
                    raise InvalidDocumentUploadError("The office document package is unsafe")
                names.add(name)
            required = (
                {"[Content_Types].xml", "word/document.xml"}
                if extension == ".docx"
                else {"[Content_Types].xml", "xl/workbook.xml"}
            )
            if not required.issubset(names):
                raise InvalidDocumentUploadError("The office document package is incomplete")
            if extension == ".xlsx" and "xl/vbaProject.bin" in names:
                raise InvalidDocumentUploadError("Macro-enabled workbooks are not supported")
    except InvalidDocumentUploadError:
        raise
    except (OSError, ValueError, zipfile.BadZipFile, zipfile.LargeZipFile) as exc:
        raise InvalidDocumentUploadError("The office document package is invalid") from exc
    finally:
        source.seek(0)


def validate_document_file(
    source: BinaryIO,
    *,
    filename: str,
    declared_media_type: str | None,
    max_file_size: int,
) -> ValidatedDocumentFile:
    safe_filename = _safe_filename(filename)
    extension = safe_filename.rsplit(".", 1)[-1].lower()
    extension = f".{extension}" if "." in safe_filename else ""
    supported_extensions = {".pdf", ".csv", ".xlsx", ".docx", ".txt", ".md", ".markdown"}
    if extension not in supported_extensions:
        raise UnsupportedDocumentTypeError("This document format is not supported")
    if max_file_size < 1:
        raise ValueError("max_file_size must be greater than zero")

    source.seek(0)
    digest = hashlib.sha256()
    byte_size = 0
    prefix = bytearray()
    suffix = bytearray()
    text_decoder = codecs.getincrementaldecoder("utf-8-sig")("strict")
    sample_text = ""
    is_text = extension in TEXT_MIME_TYPES

    try:
        while chunk := source.read(UPLOAD_READ_SIZE):
            byte_size += len(chunk)
            if byte_size > max_file_size:
                raise DocumentTooLargeError("The uploaded document exceeds the configured limit")
            digest.update(chunk)
            if len(prefix) < 4096:
                prefix.extend(chunk[: 4096 - len(prefix)])
            suffix.extend(chunk)
            if len(suffix) > 1024:
                del suffix[:-1024]
            if is_text:
                decoded = text_decoder.decode(chunk)
                if any(
                    unicodedata.category(character) == "Cc" and character not in "\t\n\r\f"
                    for character in decoded
                ):
                    raise InvalidDocumentUploadError("The text document contains binary data")
                if len(sample_text) < 8192:
                    sample_text += decoded[: 8192 - len(sample_text)]
        if is_text:
            decoded_tail = text_decoder.decode(b"", final=True)
            if decoded_tail:
                sample_text += decoded_tail[: 8192 - len(sample_text)]
    except UnicodeDecodeError as exc:
        raise InvalidDocumentUploadError("Text documents must be valid UTF-8") from exc
    finally:
        source.seek(0)

    if byte_size == 0:
        raise InvalidDocumentUploadError("The uploaded document is empty")

    if extension == ".pdf":
        header_index = prefix.find(b"%PDF-")
        if header_index < 0 or header_index > 1024 or b"%%EOF" not in suffix:
            raise InvalidDocumentUploadError("The PDF signature is invalid or incomplete")
        detected_format = DocumentFormat.PDF
        expected_media_types = {"application/pdf"}
    elif extension in OOXML_MIME_TYPES:
        _validate_ooxml_package(source, extension, max_file_size)
        detected_format = DocumentFormat.DOCX if extension == ".docx" else DocumentFormat.XLSX
        expected_media_types = {OOXML_MIME_TYPES[extension]}
    elif extension == ".csv":
        if not _matches_csv_structure(sample_text):
            raise InvalidDocumentUploadError("The CSV structure is invalid")
        detected_format = DocumentFormat.CSV
        expected_media_types = TEXT_MIME_TYPES[extension]
    elif extension in {".md", ".markdown"}:
        detected_format = DocumentFormat.MARKDOWN
        expected_media_types = TEXT_MIME_TYPES[extension]
    else:
        detected_format = DocumentFormat.TXT
        expected_media_types = TEXT_MIME_TYPES[extension]

    media_type = (
        declared_media_type.split(";", 1)[0].strip().lower()
        if declared_media_type is not None
        else ""
    )
    if media_type not in expected_media_types:
        raise UnsupportedDocumentTypeError(
            "The declared MIME type does not match the detected document format"
        )

    return ValidatedDocumentFile(
        filename=safe_filename,
        format=detected_format,
        media_type=media_type,
        byte_size=byte_size,
        checksum_sha256=digest.hexdigest(),
    )
