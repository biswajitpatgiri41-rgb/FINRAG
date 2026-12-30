"""Reusable document parsing and extraction services."""

from .docling import DoclingAnalyzer, DoclingUnavailableError
from .metrics import table_cell_accuracy
from .ocr import OCRProcessingError, OCRResult, OCRUnavailableError, TesseractOCR
from .pdf import PDFExtractionSettings, extract_pdf
from .schemas import (
    DocumentExtraction,
    ExpectedTable,
    ExtractedCell,
    ExtractedPage,
    ExtractedTable,
    ExtractionWarning,
    ExtractionWarningCode,
    TableAccuracy,
    TablePageProvenance,
    TextBlock,
)

__all__ = [
    "DoclingAnalyzer",
    "DoclingUnavailableError",
    "DocumentExtraction",
    "ExpectedTable",
    "ExtractedCell",
    "ExtractedPage",
    "ExtractedTable",
    "ExtractionWarning",
    "ExtractionWarningCode",
    "OCRProcessingError",
    "OCRResult",
    "OCRUnavailableError",
    "PDFExtractionSettings",
    "TableAccuracy",
    "TablePageProvenance",
    "TesseractOCR",
    "TextBlock",
    "extract_pdf",
    "table_cell_accuracy",
]
