"""PDF processing module for ARRS.

Extracts text from PDFs using pdfplumber (native) and pytesseract (OCR fallback).
"""

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)


@dataclass
class ExtractionResult:
    """Result of text extraction from a document."""

    text: str
    page_count: int
    ocr_applied: bool
    pages: list[str]
    metadata: dict


class PDFProcessor:
    """Extracts text from PDF files with OCR fallback."""

    def __init__(self, ocr_enabled: bool = True, ocr_lang: str = "eng"):
        self.ocr_enabled = ocr_enabled
        self.ocr_lang = ocr_lang

    def process(self, file_path: str) -> ExtractionResult:
        path = Path(file_path)
        if not path.exists():
            raise FileNotFoundError(f"File not found: {file_path}")

        suffix = path.suffix.lower()
        if suffix == ".pdf":
            return self._process_pdf(path)
        elif suffix == ".txt":
            return self._process_text(path)
        elif suffix in (".doc", ".docx"):
            return self._process_docx(path)
        else:
            raise ValueError(f"Unsupported file type: {suffix}")

    def _process_pdf(self, path: Path) -> ExtractionResult:
        pages = []
        metadata = {}
        ocr_applied = False

        try:
            import pdfplumber

            with pdfplumber.open(path) as pdf:
                metadata = pdf.metadata or {}
                for page in pdf.pages:
                    text = page.extract_text() or ""
                    if not text.strip() and self.ocr_enabled:
                        text = self._ocr_page(page)
                        if text.strip():
                            ocr_applied = True
                    pages.append(text)
        except ImportError:
            logger.warning("pdfplumber not installed, falling back to pypdf")
            pages, metadata = self._process_pdf_pypdf(path)

        full_text = "\n\n".join(pages)
        if not full_text.strip() and self.ocr_enabled:
            pages, ocr_applied = self._ocr_full_pdf(path)
            full_text = "\n\n".join(pages)

        return ExtractionResult(
            text=full_text,
            page_count=len(pages),
            ocr_applied=ocr_applied,
            pages=pages,
            metadata=metadata,
        )

    def _process_pdf_pypdf(self, path: Path) -> tuple[list[str], dict]:
        from pypdf import PdfReader

        reader = PdfReader(str(path))
        metadata = {}
        if reader.metadata:
            metadata = {
                k: str(v) for k, v in reader.metadata.items() if v is not None
            }
        pages = [page.extract_text() or "" for page in reader.pages]
        return pages, metadata

    def _ocr_page(self, page) -> str:
        try:
            import pytesseract
            from PIL import Image

            img = page.to_image(resolution=300)
            pil_img = img.original
            text = pytesseract.image_to_string(pil_img, lang=self.ocr_lang)
            return text
        except Exception as e:
            logger.warning(f"OCR failed for page: {e}")
            return ""

    def _ocr_full_pdf(self, path: Path) -> tuple[list[str], bool]:
        try:
            import pytesseract
            from pdf2image import convert_from_path

            images = convert_from_path(str(path), dpi=300)
            pages = []
            for img in images:
                text = pytesseract.image_to_string(img, lang=self.ocr_lang)
                pages.append(text)
            return pages, True
        except Exception as e:
            logger.warning(f"Full PDF OCR failed: {e}")
            return [], False

    def _process_text(self, path: Path) -> ExtractionResult:
        text = path.read_text(encoding="utf-8", errors="replace")
        return ExtractionResult(
            text=text,
            page_count=1,
            ocr_applied=False,
            pages=[text],
            metadata={"source": str(path)},
        )

    def _process_docx(self, path: Path) -> ExtractionResult:
        try:
            from docx import Document as DocxDocument

            doc = DocxDocument(str(path))
            paragraphs = [p.text for p in doc.paragraphs]
            text = "\n".join(paragraphs)
            return ExtractionResult(
                text=text,
                page_count=1,
                ocr_applied=False,
                pages=[text],
                metadata={"source": str(path)},
            )
        except ImportError:
            raise RuntimeError("python-docx is required for DOCX processing")


class BatchIngestor:
    """Batch ingest documents from a directory."""

    def __init__(self, processor: PDFProcessor, document_manager, search_engine=None):
        self.processor = processor
        self.doc_manager = document_manager
        self.search_engine = search_engine

    def ingest_directory(
        self,
        directory: str,
        case_id: int,
        recursive: bool = True,
        extensions: Optional[list[str]] = None,
    ) -> list[dict]:
        if extensions is None:
            extensions = [".pdf", ".txt", ".docx", ".doc"]

        path = Path(directory)
        if not path.is_dir():
            raise NotADirectoryError(f"Not a directory: {directory}")

        pattern = "**/*" if recursive else "*"
        files = [
            f for f in path.glob(pattern) if f.is_file() and f.suffix.lower() in extensions
        ]

        results = []
        for file_path in sorted(files):
            result = self._ingest_file(file_path, case_id)
            results.append(result)

        return results

    def _ingest_file(self, file_path: Path, case_id: int) -> dict:
        try:
            doc = self.doc_manager.create(case_id, str(file_path))
            self.doc_manager.update_status(doc.doc_id, "processing")

            extraction = self.processor.process(str(file_path))
            self.doc_manager.update_text(
                doc.doc_id,
                extraction.text,
                extraction.page_count,
                extraction.ocr_applied,
            )

            if self.search_engine:
                self.search_engine.index_document(
                    doc.id,
                    extraction.text,
                    {"case_id": case_id, "title": doc.title, "doc_id": doc.doc_id},
                )

            return {"doc_id": doc.doc_id, "status": "processed", "pages": extraction.page_count}
        except Exception as e:
            logger.error(f"Failed to ingest {file_path}: {e}")
            return {"file": str(file_path), "status": "error", "error": str(e)}
