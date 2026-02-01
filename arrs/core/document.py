"""Document management for ARRS.

Handles document CRUD operations, metadata, and status tracking.
"""

import hashlib
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Optional

from .database import Database


class DocumentStatus(str, Enum):
    PENDING = "pending"
    PROCESSING = "processing"
    PROCESSED = "processed"
    ERROR = "error"
    SKIPPED = "skipped"


@dataclass
class Document:
    """Represents a document in the administrative record."""

    doc_id: str
    case_id: int
    title: str = ""
    filename: str = ""
    file_path: str = ""
    file_type: str = ""
    file_size: int = 0
    page_count: int = 0
    text_content: str = ""
    ocr_applied: bool = False
    status: str = DocumentStatus.PENDING
    source: str = ""
    author: str = ""
    date_created: str = ""
    date_received: str = ""
    bates_begin: str = ""
    bates_end: str = ""
    id: Optional[int] = None
    created_at: Optional[str] = None
    updated_at: Optional[str] = None

    @classmethod
    def from_row(cls, row) -> "Document":
        return cls(
            id=row["id"],
            doc_id=row["doc_id"],
            case_id=row["case_id"],
            title=row["title"] or "",
            filename=row["filename"] or "",
            file_path=row["file_path"] or "",
            file_type=row["file_type"] or "",
            file_size=row["file_size"] or 0,
            page_count=row["page_count"] or 0,
            text_content=row["text_content"] or "",
            ocr_applied=bool(row["ocr_applied"]),
            status=row["status"] or DocumentStatus.PENDING,
            source=row["source"] or "",
            author=row["author"] or "",
            date_created=row["date_created"] or "",
            date_received=row["date_received"] or "",
            bates_begin=row["bates_begin"] or "",
            bates_end=row["bates_end"] or "",
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )


class DocumentManager:
    """Manages document lifecycle and operations."""

    def __init__(self, db: Database):
        self.db = db

    @staticmethod
    def generate_doc_id(prefix: str = "DOC") -> str:
        short_uuid = uuid.uuid4().hex[:8].upper()
        return f"{prefix}-{short_uuid}"

    def create(self, case_id: int, file_path: str, **kwargs) -> Document:
        path = Path(file_path)
        doc_id = kwargs.pop("doc_id", self.generate_doc_id())
        title = kwargs.pop("title", path.stem)
        filename = kwargs.pop("filename", path.name)
        file_type = kwargs.pop("file_type", path.suffix.lstrip(".").lower())
        file_size = kwargs.pop("file_size", path.stat().st_size if path.exists() else 0)

        self.db.execute(
            """INSERT INTO documents
               (case_id, doc_id, title, filename, file_path, file_type, file_size,
                source, author, date_created, date_received, bates_begin, bates_end, status)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                case_id,
                doc_id,
                title,
                filename,
                str(file_path),
                file_type,
                file_size,
                kwargs.get("source", ""),
                kwargs.get("author", ""),
                kwargs.get("date_created", ""),
                kwargs.get("date_received", ""),
                kwargs.get("bates_begin", ""),
                kwargs.get("bates_end", ""),
                DocumentStatus.PENDING,
            ),
        )
        row = self.db.fetchone("SELECT * FROM documents WHERE doc_id = ?", (doc_id,))
        return Document.from_row(row)

    def get(self, doc_id: str) -> Optional[Document]:
        row = self.db.fetchone("SELECT * FROM documents WHERE doc_id = ?", (doc_id,))
        return Document.from_row(row) if row else None

    def get_by_id(self, id: int) -> Optional[Document]:
        row = self.db.fetchone("SELECT * FROM documents WHERE id = ?", (id,))
        return Document.from_row(row) if row else None

    def list_by_case(self, case_id: int, status: Optional[str] = None) -> list[Document]:
        if status:
            rows = self.db.fetchall(
                "SELECT * FROM documents WHERE case_id = ? AND status = ? ORDER BY created_at",
                (case_id, status),
            )
        else:
            rows = self.db.fetchall(
                "SELECT * FROM documents WHERE case_id = ? ORDER BY created_at",
                (case_id,),
            )
        return [Document.from_row(r) for r in rows]

    def update_text(self, doc_id: str, text: str, page_count: int = 0, ocr: bool = False):
        self.db.execute(
            """UPDATE documents
               SET text_content = ?, page_count = ?, ocr_applied = ?,
                   status = ?, updated_at = CURRENT_TIMESTAMP
               WHERE doc_id = ?""",
            (text, page_count, ocr, DocumentStatus.PROCESSED, doc_id),
        )

    def update_status(self, doc_id: str, status: str, error_msg: str = ""):
        self.db.execute(
            """UPDATE documents
               SET status = ?, updated_at = CURRENT_TIMESTAMP
               WHERE doc_id = ?""",
            (status, doc_id),
        )

    def delete(self, doc_id: str):
        self.db.execute("DELETE FROM documents WHERE doc_id = ?", (doc_id,))

    def count_by_case(self, case_id: int) -> dict:
        rows = self.db.fetchall(
            "SELECT status, COUNT(*) as cnt FROM documents WHERE case_id = ? GROUP BY status",
            (case_id,),
        )
        return {r["status"]: r["cnt"] for r in rows}
