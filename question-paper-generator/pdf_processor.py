"""
PDF Ingestion, Extraction, Normalization, Chunking, and Caching Pipeline
Uses PyMuPDF (fitz) with OCR fallback and caching.
"""
import os
import re
import json
import hashlib
from pathlib import Path
from typing import List, Dict, Any, Optional, Tuple

import pymupdf as fitz  # PyMuPDF
from pptx import Presentation
from config import CACHE_DIR

# OCR optional import
try:
    import pytesseract
    from PIL import Image
    TESSERACT_AVAILABLE = True
except ImportError:
    TESSERACT_AVAILABLE = False


class PDFChunk:
    """Represents a text chunk extracted from a source PDF document."""
    def __init__(
        self,
        doc_name: str,
        rel_path: str,
        page_num: int,
        chunk_id: str,
        text: str,
        token_count: int = 0
    ):
        self.doc_name = doc_name
        self.rel_path = rel_path
        self.page_num = page_num
        self.chunk_id = chunk_id
        self.text = text
        self.token_count = token_count or len(text.split())

    def to_dict(self) -> Dict[str, Any]:
        return {
            "doc_name": self.doc_name,
            "rel_path": self.rel_path,
            "page_num": self.page_num,
            "chunk_id": self.chunk_id,
            "text": self.text,
            "token_count": self.token_count
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "PDFChunk":
        return cls(
            doc_name=data["doc_name"],
            rel_path=data["rel_path"],
            page_num=data["page_num"],
            chunk_id=data["chunk_id"],
            text=data["text"],
            token_count=data.get("token_count", 0)
        )


class PDFDocumentStatus:
    """Status record for a discovered PDF file."""
    def __init__(
        self,
        filepath: str,
        filename: str,
        rel_path: str,
        status: str = "Discovered",
        page_count: int = 0,
        chunk_count: int = 0,
        error_message: Optional[str] = None
    ):
        self.filepath = filepath
        self.filename = filename
        self.rel_path = rel_path
        self.status = status  # 'Success', 'Failed', 'Warning (No Text)'
        self.page_count = page_count
        self.chunk_count = chunk_count
        self.error_message = error_message

    def to_dict(self) -> Dict[str, Any]:
        return {
            "filepath": self.filepath,
            "filename": self.filename,
            "rel_path": self.rel_path,
            "status": self.status,
            "page_count": self.page_count,
            "chunk_count": self.chunk_count,
            "error_message": self.error_message
        }


def normalize_text(text: str) -> str:
    """
    Cleans extraction artifacts, preserves mathematical symbols and formulas,
    normalizes whitespace, and handles hyphenation across line breaks.
    """
    if not text:
        return ""
    # Normalize unicode spaces and nulls
    text = text.replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n")
    # Fix hyphenated words broken across lines: e.g. "com-\nputer" -> "computer"
    text = re.sub(r'(\w+)-\n(\w+)', r'\1\2', text)
    # Replace single line breaks with spaces unless followed by a bullet, number, or newline
    lines = text.split("\n")
    cleaned_lines = []
    for line in lines:
        stripped = line.strip()
        if stripped:
            cleaned_lines.append(stripped)
    text = "\n".join(cleaned_lines)
    # Collapse 3+ newlines to 2
    text = re.sub(r'\n{3,}', '\n\n', text)
    return text.strip()


def compute_file_hash(filepath: str) -> str:
    """Computes SHA256 of file for change detection and caching."""
    hasher = hashlib.sha256()
    with open(filepath, "rb") as f:
        while chunk := f.read(65536):
            hasher.update(chunk)
    return hasher.hexdigest()


class PDFProcessor:
    """Discovers, validates, extracts, chunks, and caches reference PDF materials."""

    def __init__(
        self,
        chunk_size: int = 600,
        chunk_overlap: int = 120,
        cache_dir: str = CACHE_DIR
    ):
        self.chunk_size = chunk_size
        self.chunk_overlap = chunk_overlap
        self.cache_dir = cache_dir
        os.makedirs(self.cache_dir, exist_ok=True)
        self.cache_file = os.path.join(self.cache_dir, "pdf_manifest_cache.json")
        self.cache = self._load_cache()

    def _load_cache(self) -> Dict[str, Any]:
        if os.path.exists(self.cache_file):
            try:
                with open(self.cache_file, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception:
                return {}
        return {}

    def _save_cache(self) -> None:
        try:
            with open(self.cache_file, "w", encoding="utf-8") as f:
                json.dump(self.cache, f, indent=2)
        except Exception:
            pass

    def discover_pdfs(self, folder_path: str) -> List[Path]:
        """Discovers supported reference files inside folder and subfolders."""
        folder = Path(folder_path)
        if not folder.exists() or not folder.is_dir():
            return []
        # Case-insensitive discovery
        pdfs = []
        for p in folder.rglob("*"):
            if p.is_file() and p.suffix.lower() in {".pdf", ".pptx"}:
                pdfs.append(p)
        return sorted(pdfs)

    def extract_document(
        self,
        pdf_path: Path,
        base_folder: Path
    ) -> Tuple[PDFDocumentStatus, List[PDFChunk]]:
        """
        Extracts pages and chunks a single PDF document.
        Handles encrypted, corrupted, empty, or scanned documents.
        """
        rel_path = str(pdf_path.relative_to(base_folder))
        filename = pdf_path.name
        abs_path = str(pdf_path.resolve())

        # Check file existence & non-zero size
        try:
            stat = pdf_path.stat()
            if stat.st_size == 0:
                return (
                    PDFDocumentStatus(
                        abs_path, filename, rel_path,
                        status="Failed",
                        error_message="File is completely empty (0 bytes)."
                    ),
                    []
                )
        except Exception as e:
            return (
                PDFDocumentStatus(
                    abs_path, filename, rel_path,
                    status="Failed",
                    error_message=f"Cannot read file metadata: {e}"
                ),
                []
            )

        # Check Cache
        file_hash = compute_file_hash(abs_path)
        if file_hash in self.cache:
            entry = self.cache[file_hash]
            status = PDFDocumentStatus(
                abs_path, filename, rel_path,
                status=entry["status"],
                page_count=entry["page_count"],
                chunk_count=entry["chunk_count"],
                error_message=entry.get("error_message")
            )
            chunks = [PDFChunk.from_dict(c) for c in entry.get("chunks", [])]
            return status, chunks

        # PowerPoint slides are a common source format for lecture notes.
        # Extract slide text directly, preserving slide numbers as page numbers.
        if pdf_path.suffix.lower() == ".pptx":
            return self._extract_pptx_document(pdf_path, abs_path, filename, rel_path)

        # Open and extract with PyMuPDF
        chunks: List[PDFChunk] = []
        try:
            doc = fitz.open(abs_path)
        except Exception as e:
            status = PDFDocumentStatus(
                abs_path, filename, rel_path,
                status="Failed",
                error_message=f"Corrupted or invalid PDF format: {e}"
            )
            self.cache[file_hash] = status.to_dict()
            self._save_cache()
            return status, []

        try:
            # Check password protection
            if doc.is_encrypted:
                if not doc.authenticate(""):
                    status = PDFDocumentStatus(
                        abs_path, filename, rel_path,
                        status="Failed",
                        error_message="Document is password protected and cannot be opened."
                    )
                    self.cache[file_hash] = status.to_dict()
                    self._save_cache()
                    doc.close()
                    return status, []

            page_count = len(doc)
            if page_count == 0:
                status = PDFDocumentStatus(
                    abs_path, filename, rel_path,
                    status="Failed",
                    error_message="Document contains 0 pages."
                )
                self.cache[file_hash] = status.to_dict()
                self._save_cache()
                doc.close()
                return status, []

            total_text_length = 0

            for page_index in range(page_count):
                page_num = page_index + 1
                page = doc.load_page(page_index)
                raw_text = page.get_text("text")

                # If no text extracted, try OCR fallback if tesseract is available
                if not raw_text.strip():
                    if TESSERACT_AVAILABLE:
                        try:
                            pix = page.get_pixmap(dpi=150)
                            img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
                            raw_text = pytesseract.image_to_string(img)
                        except Exception:
                            raw_text = ""
                    else:
                        raw_text = ""

                cleaned = normalize_text(raw_text)
                total_text_length += len(cleaned)

                if cleaned:
                    page_chunks = self._chunk_page_text(cleaned, filename, rel_path, page_num)
                    chunks.extend(page_chunks)

            doc.close()

            # Assess status based on extractable text
            if total_text_length == 0:
                ocr_hint = " (OCR is unavailable; install Tesseract-OCR for scanned images)" if not TESSERACT_AVAILABLE else ""
                status = PDFDocumentStatus(
                    abs_path, filename, rel_path,
                    status="Warning (No Text)",
                    page_count=page_count,
                    chunk_count=0,
                    error_message=f"No extractable text found in {page_count} pages{ocr_hint}."
                )
            else:
                status = PDFDocumentStatus(
                    abs_path, filename, rel_path,
                    status="Success",
                    page_count=page_count,
                    chunk_count=len(chunks)
                )

            # Store in cache
            self.cache[file_hash] = {
                **status.to_dict(),
                "chunks": [c.to_dict() for c in chunks]
            }
            self._save_cache()
            return status, chunks

        except Exception as e:
            if not doc.is_closed:
                doc.close()
            status = PDFDocumentStatus(
                abs_path, filename, rel_path,
                status="Failed",
                error_message=f"Extraction failure: {e}"
            )
            self.cache[file_hash] = status.to_dict()
            self._save_cache()
            return status, []

    def _extract_pptx_document(
        self, pptx_path: Path, abs_path: str, filename: str, rel_path: str
    ) -> Tuple[PDFDocumentStatus, List[PDFChunk]]:
        """Extracts editable text from a PowerPoint presentation."""
        file_hash = compute_file_hash(abs_path)
        if file_hash in self.cache:
            entry = self.cache[file_hash]
            return (
                PDFDocumentStatus(
                    abs_path, filename, rel_path,
                    status=entry["status"], page_count=entry["page_count"],
                    chunk_count=entry["chunk_count"], error_message=entry.get("error_message")
                ),
                [PDFChunk.from_dict(c) for c in entry.get("chunks", [])]
            )
        chunks = []
        try:
            presentation = Presentation(abs_path)
            for slide_num, slide in enumerate(presentation.slides, start=1):
                pieces = []
                for shape in slide.shapes:
                    if getattr(shape, "has_text_frame", False):
                        pieces.extend(
                            paragraph.text.strip()
                            for paragraph in shape.text_frame.paragraphs
                            if paragraph.text.strip()
                        )
                    if getattr(shape, "has_table", False):
                        for row in shape.table.rows:
                            pieces.append(" | ".join(cell.text.strip() for cell in row.cells if cell.text.strip()))
                text = normalize_text("\n".join(pieces))
                if text:
                    chunks.extend(self._chunk_page_text(text, filename, rel_path, slide_num))
            if chunks:
                status = PDFDocumentStatus(
                    abs_path, filename, rel_path, status="Success",
                    page_count=len(presentation.slides), chunk_count=len(chunks)
                )
                entry = {**status.to_dict(), "chunks": [chunk.to_dict() for chunk in chunks]}
            else:
                status = PDFDocumentStatus(
                    abs_path, filename, rel_path, status="Warning (No Text)",
                    page_count=len(presentation.slides), chunk_count=0,
                    error_message="No editable text found in slides; image-only slides need OCR or conversion to searchable PDF."
                )
                entry = {**status.to_dict(), "chunks": []}
        except Exception as exc:
            status = PDFDocumentStatus(
                abs_path, filename, rel_path, status="Failed",
                error_message=f"Invalid or unreadable PowerPoint file: {exc}"
            )
            entry = {**status.to_dict(), "chunks": []}
        self.cache[file_hash] = entry
        self._save_cache()
        return status, chunks if status.status == "Success" else []

    def _chunk_page_text(
        self,
        text: str,
        filename: str,
        rel_path: str,
        page_num: int
    ) -> List[PDFChunk]:
        """Splits page text into overlapping segments."""
        chunks = []
        if len(text) <= self.chunk_size:
            chunk_id = f"{filename}_p{page_num}_c1"
            chunks.append(PDFChunk(filename, rel_path, page_num, chunk_id, text))
            return chunks

        start = 0
        idx = 1
        while start < len(text):
            end = min(start + self.chunk_size, len(text))
            # Try to break at a period, newline, or space near the end
            if end < len(text):
                break_point = max(
                    text.rfind(". ", start, end),
                    text.rfind("\n", start, end),
                    text.rfind(" ", start, end)
                )
                if break_point > start + (self.chunk_size // 2):
                    end = break_point + 1

            chunk_text = text[start:end].strip()
            if chunk_text:
                chunk_id = f"{filename}_p{page_num}_c{idx}"
                chunks.append(PDFChunk(filename, rel_path, page_num, chunk_id, chunk_text))
                idx += 1

            if end >= len(text):
                break
            start = max(start + 1, end - self.chunk_overlap)

        return chunks

    def process_folder(
        self,
        folder_path: str,
        progress_callback=None
    ) -> Dict[str, Any]:
        """
        Processes all discovered PDFs in folder.
        Returns detailed summary and all extracted chunks.
        """
        base_folder = Path(folder_path)
        pdf_paths = self.discover_pdfs(folder_path)

        statuses: List[PDFDocumentStatus] = []
        all_chunks: List[PDFChunk] = []

        total = len(pdf_paths)
        for i, pdf_path in enumerate(pdf_paths):
            if progress_callback:
                progress_callback(i + 1, total, pdf_path.name)
            status, chunks = self.extract_document(pdf_path, base_folder)
            statuses.append(status)
            all_chunks.extend(chunks)

        success_count = sum(1 for s in statuses if s.status == "Success")
        failed_count = sum(1 for s in statuses if s.status == "Failed")
        warning_count = sum(1 for s in statuses if "Warning" in s.status)

        return {
            "total_discovered": total,
            "success_count": success_count,
            "failed_count": failed_count,
            "warning_count": warning_count,
            "statuses": statuses,
            "chunks": all_chunks
        }
