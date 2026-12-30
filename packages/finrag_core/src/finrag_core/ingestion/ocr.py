"""Optional, bounded Tesseract OCR adapter for scanned PDF pages."""

import csv
import io
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol


class OCRUnavailableError(RuntimeError):
    """Raised when OCR was requested but its executable is unavailable."""


class OCRProcessingError(RuntimeError):
    """Raised when OCR cannot process a rendered page."""


@dataclass(frozen=True)
class OCRResult:
    text: str
    confidence: float | None


class OCRBackend(Protocol):
    def recognize(self, image: bytes) -> OCRResult:
        """Recognize text in a bounded raster image."""


class TesseractOCR:
    def __init__(
        self,
        executable: str | None = None,
        *,
        timeout_seconds: float = 20,
        max_image_bytes: int = 20 * 1024 * 1024,
    ) -> None:
        if executable:
            configured_path = Path(executable)
            self.executable = (
                str(configured_path) if configured_path.is_file() else shutil.which(executable)
            )
        else:
            self.executable = shutil.which("tesseract")
        self.timeout_seconds = timeout_seconds
        self.max_image_bytes = max_image_bytes
        if timeout_seconds <= 0 or max_image_bytes < 1:
            raise ValueError("OCR limits must be positive")

    @property
    def available(self) -> bool:
        return self.executable is not None

    def recognize(self, image: bytes) -> OCRResult:
        if self.executable is None:
            raise OCRUnavailableError("Tesseract OCR is not installed or configured")
        if not image or len(image) > self.max_image_bytes:
            raise OCRProcessingError("Rendered OCR image is empty or exceeds the configured limit")

        try:
            result = subprocess.run(
                [self.executable, "stdin", "stdout", "--psm", "6", "tsv"],
                input=image,
                capture_output=True,
                timeout=self.timeout_seconds,
                check=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except subprocess.TimeoutExpired as exc:
            raise OCRProcessingError("Tesseract exceeded its page timeout") from exc
        except OSError as exc:
            raise OCRProcessingError("Tesseract could not be started") from exc

        if result.returncode != 0:
            raise OCRProcessingError("Tesseract failed to process the rendered page")

        try:
            reader = csv.DictReader(
                io.StringIO(result.stdout.decode("utf-8", errors="replace")),
                delimiter="\t",
            )
            words: list[str] = []
            confidences: list[float] = []
            for row in reader:
                word = (row.get("text") or "").strip()
                if not word:
                    continue
                words.append(word)
                try:
                    confidence = float(row.get("conf") or "")
                except ValueError:
                    continue
                if 0 <= confidence <= 100:
                    confidences.append(confidence / 100)
        except (csv.Error, UnicodeError) as exc:
            raise OCRProcessingError("Tesseract returned invalid structured output") from exc
        return OCRResult(
            text=" ".join(words),
            confidence=(sum(confidences) / len(confidences)) if confidences else None,
        )
